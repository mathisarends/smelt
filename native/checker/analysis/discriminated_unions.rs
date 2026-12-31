//! Unions whose members are told apart by one field: the one a Pydantic `Field` names,
//! or the only one every member declares with a different single literal value.
use super::bindings::{
    BindingCounts, Coverage, Names, direct_import_bindings, qualified_name, root_name, typing_name,
};
use super::definitions::{Definition, Definitions, MAX_HOPS};
use super::nodes::{parse_eval, subscript_parts};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    Expr, ExprStringLiteral, ModModule, Operator, Stmt, StmtAnnAssign, StmtClassDef,
};
use ruff_text_size::{Ranged, TextRange};
use std::collections::HashMap;

const ANNOTATED: [&str; 2] = ["typing.Annotated", "typing_extensions.Annotated"];
const LITERALS: [&str; 2] = ["typing.Literal", "typing_extensions.Literal"];
const TYPE_ALIASES: [&str; 2] = ["typing.TypeAlias", "typing_extensions.TypeAlias"];
/// Subscripts that qualify a field whose type is their first argument.
const QUALIFIERS: [&str; 8] = [
    "typing.Annotated",
    "typing_extensions.Annotated",
    "typing.Required",
    "typing_extensions.Required",
    "typing.NotRequired",
    "typing_extensions.NotRequired",
    "typing.ReadOnly",
    "typing_extensions.ReadOnly",
];
const PYDANTIC_FIELDS: [&str; 2] = ["pydantic.Field", "pydantic.fields.Field"];

/// A project class that a union names.
pub struct Member<'a> {
    /// The canonical name of the class.
    pub name: String,
    /// The index of its module in the project sources.
    pub module: usize,
    pub class: &'a StmtClassDef,
}

/// A union and the field that tells its members apart.
pub struct DiscriminatedUnion<'a> {
    /// The index of the module that writes the union.
    pub module: usize,
    /// The alias the union is assigned to. A declared union can stand anywhere.
    pub alias: Option<&'a str>,
    pub field: &'a str,
    /// The literal in `Field(discriminator=...)`; `None` when the members alone decide.
    pub declared: Option<&'a ExprStringLiteral>,
    /// The alias statement, or the literal of a declared union.
    pub range: TextRange,
    /// The members that are project classes.
    pub members: Vec<Member<'a>>,
    /// Whether `members` is the whole union.
    pub complete: bool,
}

/// Every discriminated union the project writes, in the order of `sources`.
///
/// A union is structural when it is the value of a top-level alias, each member is a
/// uniquely bound project class, and exactly one field is declared in every member with
/// a single string or enum member in its `Literal`, different in each.
pub fn discriminated_unions<'a>(
    definitions: &Definitions<'a>,
    sources: &'a [(&'a SourceFile, &'a ParsedSource)],
) -> Vec<DiscriminatedUnion<'a>> {
    sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (file, parsed))| {
            let mut resolver = Resolver {
                definitions,
                sources,
                counts: HashMap::new(),
            };
            let declared = declared_keys(file, parsed);
            let mut found = Vec::new();
            for statement in &parsed.module().body {
                let hides_key = declared
                    .iter()
                    .any(|item| statement.range().contains_range(item.key.range()));
                if !hides_key {
                    found.extend(resolver.structural(module, statement));
                }
            }
            found.extend(declared.into_iter().map(|item| {
                let (members, complete) = resolver.members(module, item.union);
                DiscriminatedUnion {
                    module,
                    alias: None,
                    field: item.key.value.to_str(),
                    declared: Some(item.key),
                    range: item.key.range(),
                    members,
                    complete,
                }
            }));
            found
        })
        .collect()
}

/// The annotated attribute `name` that `class` declares itself, if it does so once.
pub fn own_field<'a>(class: &'a StmtClassDef, name: &str) -> Option<&'a StmtAnnAssign> {
    let mut declared = class.body.iter().filter_map(|statement| {
        let node = statement.as_ann_assign_stmt()?;
        (node.target.as_name_expr()?.id.as_str() == name).then_some(node)
    });
    let first = declared.next()?;
    declared.next().is_none().then_some(first)
}

/// A literal `Field(discriminator="...")` and the explicit union it belongs to.
struct DeclaredKey<'a> {
    key: &'a ExprStringLiteral,
    union: &'a Expr,
}

fn declared_keys<'a>(file: &SourceFile, parsed: &'a ParsedSource) -> Vec<DeclaredKey<'a>> {
    // Every supported spelling writes the keyword in the source.
    if !parsed.text.text.contains("discriminator") {
        return Vec::new();
    }
    let module = parsed.module();
    let counts = BindingCounts::new(module, Coverage::Full);
    if counts.get("*") > 0 {
        return Vec::new();
    }
    let mut imports = direct_import_bindings(module, &file.module, file.is_package);
    imports.retain(|name, _| counts.get(name) == 1);
    let mut fields = Fields {
        imports,
        keys: Vec::new(),
    };
    fields.visit_body(&module.body);
    fields.keys
}

struct Fields<'a> {
    imports: Names<'a>,
    keys: Vec<DeclaredKey<'a>>,
}

impl<'a> Fields<'a> {
    fn is_union(&self, expr: &Expr) -> bool {
        match expr {
            Expr::BinOp(op) => op.op == Operator::BitOr,
            Expr::Subscript(item) => {
                typing_name(&item.value, &self.imports) == Some("Union")
                    && subscript_parts(&item.slice).len() > 1
            }
            _ => false,
        }
    }

    fn field(&mut self, union: &'a Expr, expr: &'a Expr) {
        let Expr::Call(call) = expr else { return };
        let name = qualified_name(&call.func, &self.imports);
        if !name.is_some_and(|name| PYDANTIC_FIELDS.contains(&name.as_str())) {
            return;
        }
        for keyword in &call.arguments.keywords {
            if keyword
                .arg
                .as_ref()
                .is_some_and(|arg| arg.as_str() == "discriminator")
                && let Expr::StringLiteral(key) = &keyword.value
            {
                self.keys.push(DeclaredKey { key, union });
            }
        }
    }
}

impl<'a> Visitor<'a> for Fields<'a> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        if let Stmt::AnnAssign(node) = stmt
            && self.is_union(&node.annotation)
            && let Some(value) = node.value.as_deref()
        {
            self.field(&node.annotation, value);
        }
        visitor::walk_stmt(self, stmt);
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        if let Expr::Subscript(item) = expr
            && typing_name(&item.value, &self.imports) == Some("Annotated")
            && let [base, metadata @ ..] = subscript_parts(&item.slice)
            && self.is_union(base)
        {
            for value in metadata {
                self.field(base, value);
            }
        }
        visitor::walk_expr(self, expr);
    }
}

/// The single value of a discriminator's `Literal`.
#[derive(PartialEq, Eq)]
enum Tag {
    Text(String),
    /// The canonical name of an enum member.
    EnumMember(String),
}

struct Resolver<'d, 'a> {
    definitions: &'d Definitions<'a>,
    sources: &'a [(&'a SourceFile, &'a ParsedSource)],
    /// The binding counts of each module a union's names were looked up in.
    counts: HashMap<usize, BindingCounts<'a>>,
}

impl<'a> Resolver<'_, 'a> {
    fn structural(&mut self, module: usize, statement: &'a Stmt) -> Option<DiscriminatedUnion<'a>> {
        let (alias, value) = self.alias(module, statement)?;
        if !self.is_union(module, value, 0) {
            return None;
        }
        let (members, complete) = self.members(module, value);
        if !complete || members.len() < 2 {
            return None;
        }
        let field = self.discriminator(&members)?;
        Some(DiscriminatedUnion {
            module,
            alias: Some(alias),
            field,
            declared: None,
            range: statement.range(),
            members,
            complete,
        })
    }

    /// The name and value of a `type` statement, an explicit `TypeAlias` or a plain
    /// assignment, whose value may be a type.
    fn alias(&self, module: usize, statement: &'a Stmt) -> Option<(&'a str, &'a Expr)> {
        let (target, value) = match statement {
            Stmt::TypeAlias(node) => (node.name.as_ref(), node.value.as_ref()),
            Stmt::AnnAssign(node)
                if self
                    .definitions
                    .is_one_of(module, &node.annotation, &TYPE_ALIASES) =>
            {
                (node.target.as_ref(), node.value.as_deref()?)
            }
            Stmt::Assign(node) => {
                // A string is a type only where the statement says so.
                let ([target], false) =
                    (node.targets.as_slice(), node.value.is_string_literal_expr())
                else {
                    return None;
                };
                (target, node.value.as_ref())
            }
            _ => return None,
        };
        Some((target.as_name_expr()?.id.as_str(), value))
    }

    /// Whether `expression` writes its members out: `A | B`, `Union[A, B]`, or one of the
    /// two as the type of an `Annotated` or in quotes.
    fn is_union(&self, module: usize, expression: &Expr, depth: usize) -> bool {
        if depth > MAX_HOPS {
            return false;
        }
        match expression {
            Expr::BinOp(node) => node.op == Operator::BitOr,
            Expr::StringLiteral(text) => parse_eval(text.value.to_str())
                .is_some_and(|parsed| self.is_union(module, parsed.expr(), depth + 1)),
            Expr::Subscript(item) => {
                let parts = subscript_parts(&item.slice);
                if self.definitions.is_one_of(module, &item.value, &ANNOTATED) {
                    parts
                        .first()
                        .is_some_and(|base| self.is_union(module, base, depth + 1))
                } else {
                    parts.len() > 1
                        && self
                            .definitions
                            .is_one_of(module, &item.value, &["typing.Union"])
                }
            }
            _ => false,
        }
    }

    /// The project classes `union` names, and whether it names nothing else.
    fn members(&mut self, module: usize, union: &Expr) -> (Vec<Member<'a>>, bool) {
        let mut found = Vec::new();
        let complete = self.collect(module, union, 0, &mut found);
        (found, complete)
    }

    /// Add the classes of `expression` to `found`; false when a part of it is anything else.
    fn collect(
        &mut self,
        module: usize,
        expression: &Expr,
        hops: usize,
        found: &mut Vec<Member<'a>>,
    ) -> bool {
        if hops > MAX_HOPS {
            return false;
        }
        match expression {
            Expr::StringLiteral(text) => parse_eval(text.value.to_str())
                .is_some_and(|parsed| self.collect(module, parsed.expr(), hops + 1, found)),
            Expr::BinOp(node) if node.op == Operator::BitOr => {
                let left = self.collect(module, &node.left, hops, found);
                self.collect(module, &node.right, hops, found) && left
            }
            Expr::Subscript(item) => {
                let parts = subscript_parts(&item.slice);
                if self.definitions.is_one_of(module, &item.value, &ANNOTATED) {
                    parts
                        .first()
                        .is_some_and(|base| self.collect(module, base, hops, found))
                } else if self
                    .definitions
                    .is_one_of(module, &item.value, &["typing.Union"])
                {
                    let mut complete = true;
                    for part in parts {
                        complete &= self.collect(module, part, hops, found);
                    }
                    complete
                } else {
                    false
                }
            }
            Expr::Name(_) | Expr::Attribute(_) => self.named(module, expression, hops, found),
            _ => false,
        }
    }

    fn named(
        &mut self,
        module: usize,
        expression: &Expr,
        hops: usize,
        found: &mut Vec<Member<'a>>,
    ) -> bool {
        if !self.is_bound_once(module, expression) {
            return false;
        }
        let Some(name) = self.definitions.qualified(module, expression) else {
            return false;
        };
        let Some(located) = self.definitions.get(&name) else {
            return false;
        };
        match located.definition {
            Definition::Class(class) => {
                if !found.iter().any(|member| member.name == name) {
                    found.push(Member {
                        name,
                        module: located.module,
                        class,
                    });
                }
                true
            }
            Definition::Value(value) => self.collect(located.module, value, hops + 1, found),
            _ => false,
        }
    }

    /// A second binding or a wildcard import can give the name another meaning.
    fn is_bound_once(&mut self, module: usize, expression: &Expr) -> bool {
        let Some(root) = root_name(expression) else {
            return false;
        };
        let tree: &'a ModModule = self.sources[module].1.module();
        let counts = self
            .counts
            .entry(module)
            .or_insert_with(|| BindingCounts::new(tree, Coverage::Full));
        counts.get(root) == 1 && counts.get("*") == 0
    }

    /// The only field that every member declares with a different single literal value.
    fn discriminator(&self, members: &[Member<'a>]) -> Option<&'a str> {
        let (first, rest) = members.split_first()?;
        let rest: Vec<HashMap<&str, Tag>> = rest.iter().map(|member| self.tags(member)).collect();
        let mut candidates = self.tags(first).into_iter().filter(|(name, tag)| {
            let mut seen = vec![tag];
            rest.iter().all(|tags| {
                let known = tags.get(name);
                let distinct = known.is_some_and(|other| {
                    std::mem::discriminant(other) == std::mem::discriminant(tag)
                        && !seen.contains(&other)
                });
                seen.extend(known);
                distinct
            })
        });
        let (name, _) = candidates.next()?;
        candidates.next().is_none().then_some(name)
    }

    /// The fields `member` declares once, each with a single string or enum member in
    /// its `Literal`.
    fn tags(&self, member: &Member<'a>) -> HashMap<&'a str, Tag> {
        let mut found: HashMap<&'a str, Option<Tag>> = HashMap::new();
        for statement in &member.class.body {
            let Stmt::AnnAssign(node) = statement else {
                continue;
            };
            let Some(target) = node.target.as_name_expr() else {
                continue;
            };
            let tag = tag(self.definitions, member.module, &node.annotation, 0, None);
            found
                .entry(target.id.as_str())
                .and_modify(|known| *known = None)
                .or_insert(tag);
        }
        found
            .into_iter()
            .filter_map(|(name, tag)| Some((name, tag?)))
            .collect()
    }
}

pub fn string_tag(
    definitions: &Definitions<'_>,
    module: usize,
    annotation: &Expr,
    bindings: &Names<'_>,
) -> Option<String> {
    match tag(definitions, module, annotation, 0, Some(bindings))? {
        Tag::Text(value) => Some(value),
        Tag::EnumMember(_) => None,
    }
}

fn tag(
    definitions: &Definitions<'_>,
    module: usize,
    annotation: &Expr,
    depth: usize,
    bindings: Option<&Names<'_>>,
) -> Option<Tag> {
    if depth > MAX_HOPS {
        return None;
    }
    match annotation {
        Expr::StringLiteral(text) => {
            let parsed = parse_eval(text.value.to_str())?;
            tag(definitions, module, parsed.expr(), depth + 1, bindings)
        }
        Expr::Subscript(item) => {
            if let Some(names) = bindings {
                typing_name(&item.value, names)?;
            }
            let parts = subscript_parts(&item.slice);
            if definitions.is_one_of(module, &item.value, &QUALIFIERS) {
                return tag(definitions, module, parts.first()?, depth + 1, bindings);
            }
            if !definitions.is_one_of(module, &item.value, &LITERALS) {
                return None;
            }
            match parts {
                [Expr::StringLiteral(value)] => Some(Tag::Text(value.value.to_str().to_owned())),
                [value @ Expr::Attribute(_)] => definitions
                    .attribute_path(module, value)
                    .map(Tag::EnumMember),
                _ => None,
            }
        }
        _ => None,
    }
}
