//! modeling/prefer-str-enum-alias: a named `Literal` of string values that several modules
//! use as a type and compare directly with raw strings.
use super::enum_values::string_enums;
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, root_name, typing_bindings, typing_name,
};
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::nodes::{parse_eval, subscript_parts, walk_statements};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{CmpOp, Expr, ExprSubscript, Operator, Pattern, Stmt, StmtFunctionDef};
use ruff_text_size::{Ranged, TextRange};
use serde_json::{Value, json};
use std::collections::{BTreeSet, HashMap};

const MIN_VALUES: usize = 3;
const MAX_USES: usize = 5;
/// `enum.StrEnum` is new in Python 3.11.
const STR_ENUM: (u64, u64) = (3, 11);
const TYPE_ALIASES: [&str; 2] = ["typing.TypeAlias", "typing_extensions.TypeAlias"];
const HINT: &str = "If the project owns these values, name them in a shared StrEnum, annotate \
    with it and compare with its members. Keep the exact strings.";

/// A uniquely bound top-level alias of a `Literal` that holds only strings.
struct Alias<'a> {
    /// The index of the defining module in the project sources.
    module: usize,
    name: &'a str,
    /// The distinct strings in source order.
    values: Vec<String>,
    range: TextRange,
}

/// One place that uses an alias as a type.
struct Use {
    alias: usize,
    default: Option<String>,
    returned: BTreeSet<String>,
    compared: BTreeSet<String>,
    module: usize,
    range: TextRange,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let aliases: Vec<Alias<'_>> = context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (file, parsed))| {
            let target = context.targets.for_path(&file.absolute);
            if target.below(STR_ENUM.0, STR_ENUM.1) {
                return Vec::new();
            }
            literal_aliases(module, parsed)
        })
        .collect();
    if aliases.is_empty() {
        return Vec::new();
    }
    let mut shared: Vec<(&Alias<'_>, Vec<Use>)> = aliases
        .iter()
        .zip(uses(context, &aliases))
        .filter_map(|(alias, mut uses)| {
            prioritize_pair(&mut uses)?;
            Some((alias, uses))
        })
        .collect();
    if shared.is_empty() {
        return Vec::new();
    }
    // typing/literal-duplicates-enum names the enum that already holds these values.
    let enums = string_enums(context);
    shared.retain(|(alias, _)| {
        let package = root_package(&context.sources[alias.module].0.module);
        let values: BTreeSet<&str> = alias.values.iter().map(String::as_str).collect();
        !enums.iter().any(|item| {
            root_package(&item.name) == package
                && item.available_from(context, &context.sources[alias.module].0.module)
                && item
                    .values
                    .iter()
                    .map(String::as_str)
                    .eq(values.iter().copied())
        })
    });
    shared
        .into_iter()
        .map(|(alias, uses)| finding(context, alias, uses))
        .collect()
}

/// Keep both sides in the bounded evidence list even when the alias has many users.
fn prioritize_pair(uses: &mut [Use]) -> Option<()> {
    let producers: Vec<_> = uses
        .iter()
        .enumerate()
        .filter(|(_, item)| item.default.is_some() || !item.returned.is_empty())
        .collect();
    if producers.is_empty() {
        return None;
    }
    for (consumer, read) in uses
        .iter()
        .enumerate()
        .filter(|(_, item)| !item.compared.is_empty())
    {
        let producer = producers.iter().find(|(_, write)| {
            write.module != read.module
                && write
                    .default
                    .iter()
                    .chain(&write.returned)
                    .any(|value| read.compared.iter().any(|other| other != value))
        });
        if let Some(&(producer, _)) = producer {
            uses.swap(0, consumer);
            uses.swap(1, if producer == 0 { consumer } else { producer });
            return Some(());
        }
    }
    None
}

fn root_package(module: &str) -> &str {
    module.split('.').next().unwrap_or(module)
}

fn finding(
    context: &StructureContext<'_>,
    alias: &Alias<'_>,
    mut uses: Vec<Use>,
) -> StructureFinding {
    let (file, parsed) = context.sources[alias.module];
    let (line, column) = parsed.text.position(usize::from(alias.range.start()));
    let (end_line, end_column) = parsed.text.position(usize::from(alias.range.end()));
    let consumer = &context.sources[uses[0].module].0.module;
    let producer = &context.sources[uses[1].module].0.module;
    uses[2..].sort_by_key(|item| (&context.sources[item.module].0.path, item.range.start()));
    let modules: BTreeSet<&str> = uses
        .iter()
        .map(|item| context.sources[item.module].0.module.as_str())
        .collect();
    let listed: Vec<Value> = uses
        .iter()
        .take(MAX_USES)
        .map(|item| {
            let (source, used) = context.sources[item.module];
            let (line, column) = used.text.position(usize::from(item.range.start()));
            json!({"path": source.path, "line": line, "column": column + 1})
        })
        .collect();
    let compared: BTreeSet<_> = uses.iter().flat_map(|item| &item.compared).collect();
    let returned: BTreeSet<_> = uses.iter().flat_map(|item| &item.returned).collect();
    let defaults: BTreeSet<_> = uses.iter().flat_map(|item| &item.default).collect();
    StructureFinding {
        message: format!(
            "{} declares {} string values. {producer} supplies a raw value and {consumer} compares one.",
            alias.name,
            alias.values.len()
        ),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        end_line: Some(end_line),
        end_column: Some(end_column + 1),
        source_module: Some(file.module.clone()),
        expected: json!({
            "alias": alias.name,
            "values": alias.values,
            "modules": modules,
            "compared": compared,
            "defaults": defaults,
            "returned": returned,
            "producer": producer,
            "consumer": consumer,
            "uses": listed,
            "uses_truncated": uses.len() > listed.len(),
            "python": context.targets.for_path(&file.absolute).to_json(),
            "automatic_rewrite": false,
        }),
        hint: HINT.to_owned(),
        ..StructureFinding::default()
    }
}

/// The module's top-level aliases of a `Literal` with at least three strings and nothing else.
fn literal_aliases(module: usize, parsed: &ParsedSource) -> Vec<Alias<'_>> {
    // Every supported direct import or access spells Literal in the source.
    if !parsed.text.text.contains("Literal") {
        return Vec::new();
    }
    let tree = parsed.module();
    let bindings = typing_bindings(tree);
    if bindings.is_empty() {
        return Vec::new();
    }
    let counts = BindingCounts::new(tree, Coverage::Full);
    let mut found = Vec::new();
    for statement in &tree.body {
        let Some((name, Expr::Subscript(value))) = alias_value(statement, &bindings) else {
            continue;
        };
        if counts.get(name) != 1 || typing_name(&value.value, &bindings) != Some("Literal") {
            continue;
        }
        let mut values = Vec::new();
        if collect_strings(value, &bindings, &mut values) && values.len() >= MIN_VALUES {
            found.push(Alias {
                module,
                name,
                values,
                range: statement.range(),
            });
        }
    }
    found
}

/// The name and value of a `type` statement, an explicit `TypeAlias` or a plain assignment.
fn alias_value<'a>(statement: &'a Stmt, bindings: &Names<'_>) -> Option<(&'a str, &'a Expr)> {
    let (name, value) = match statement {
        Stmt::TypeAlias(node) if node.type_params.is_none() => (&node.name, &node.value),
        Stmt::AnnAssign(node) if typing_name(&node.annotation, bindings) == Some("TypeAlias") => {
            (&node.target, node.value.as_ref()?)
        }
        Stmt::Assign(node) => {
            let [target] = node.targets.as_slice() else {
                return None;
            };
            return Some((target.as_name_expr()?.id.as_str(), &node.value));
        }
        _ => return None,
    };
    Some((name.as_name_expr()?.id.as_str(), value))
}

/// Add the distinct strings of a `Literal` to `values`; false when it holds anything else.
fn collect_strings(node: &ExprSubscript, bindings: &Names<'_>, values: &mut Vec<String>) -> bool {
    subscript_parts(&node.slice).iter().all(|part| match part {
        Expr::StringLiteral(item) => {
            let value = item.value.to_str();
            if !values.iter().any(|known| known == value) {
                values.push(value.to_owned());
            }
            true
        }
        Expr::Subscript(nested) if typing_name(&nested.value, bindings) == Some("Literal") => {
            collect_strings(nested, bindings, values)
        }
        _ => false,
    })
}

/// Where the project uses each alias as a type.
fn uses(context: &StructureContext<'_>, aliases: &[Alias<'_>]) -> Vec<Vec<Use>> {
    let by_name: HashMap<String, usize> = aliases
        .iter()
        .enumerate()
        .map(|(index, alias)| {
            let module = &context.sources[alias.module].0.module;
            (format!("{module}.{}", alias.name), index)
        })
        .collect();
    let definitions = context.definitions();
    let found: Vec<Use> = context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (_, parsed))| {
            let mut collector = UseCollector {
                definitions,
                by_name: &by_name,
                aliases,
                module,
                parsed,
                counts: None,
                found: Vec::new(),
            };
            for statement in walk_statements(parsed.module()) {
                collector.statement(statement);
            }
            collector.found
        })
        .collect();
    let mut grouped: Vec<Vec<Use>> = aliases.iter().map(|_| Vec::new()).collect();
    for item in found {
        grouped[item.alias].push(item);
    }
    grouped
}

struct UseCollector<'a> {
    definitions: &'a Definitions<'a>,
    /// The canonical name of each alias.
    by_name: &'a HashMap<String, usize>,
    aliases: &'a [Alias<'a>],
    module: usize,
    parsed: &'a ParsedSource,
    /// Counted for the first annotation that names an alias; most modules have none.
    counts: Option<BindingCounts<'a>>,
    found: Vec<Use>,
}

impl UseCollector<'_> {
    fn statement(&mut self, statement: &Stmt) {
        match statement {
            Stmt::FunctionDef(node) => self.function(node),
            Stmt::AnnAssign(node) => {
                self.typed_value(&node.annotation, node.value.as_deref());
                if let Some(value) = &node.value
                    && self
                        .definitions
                        .is_one_of(self.module, &node.annotation, &TYPE_ALIASES)
                {
                    self.alias(value);
                }
            }
            Stmt::TypeAlias(node) => self.alias(&node.value),
            _ => {}
        }
    }

    /// The types another alias combines; the bare name only renames the alias.
    fn alias(&mut self, value: &Expr) {
        if !matches!(value, Expr::Name(_) | Expr::Attribute(_)) {
            self.annotation(value, None);
        }
    }

    fn function(&mut self, node: &StmtFunctionDef) {
        let mut bound = None;
        for parameter in node
            .parameters
            .posonlyargs
            .iter()
            .chain(&node.parameters.args)
            .chain(&node.parameters.kwonlyargs)
        {
            let Some(annotation) = parameter.parameter.annotation.as_deref() else {
                continue;
            };
            let Some(index) = self.typed_value(annotation, parameter.default.as_deref()) else {
                continue;
            };
            let name = parameter.parameter.name.as_str();
            let counts =
                bound.get_or_insert_with(|| BindingCounts::direct_of_statements(&node.body));
            if counts.get(name) == 0 {
                let item = &mut self.found[index];
                Comparisons {
                    name,
                    values: &self.aliases[item.alias].values,
                    found: &mut item.compared,
                }
                .visit_body(&node.body);
            }
        }
        for parameter in [&node.parameters.vararg, &node.parameters.kwarg]
            .into_iter()
            .flatten()
        {
            if let Some(annotation) = &parameter.annotation {
                self.annotation(annotation, None);
            }
        }
        if let Some(returns) = &node.returns
            && let Some(index) = self.typed_value(returns, None)
        {
            let item = &mut self.found[index];
            Returns {
                values: &self.aliases[item.alias].values,
                found: &mut item.returned,
            }
            .visit_body(&node.body);
        }
    }

    /// Nested aliases count as type uses, but a list of states is not itself a state.
    fn typed_value(&mut self, annotation: &Expr, default: Option<&Expr>) -> Option<usize> {
        let index = self.found.len();
        self.annotation(annotation, None);
        let item = self.found.get_mut(index)?;
        if !direct_annotation(annotation) {
            return None;
        }
        if let Some(Expr::StringLiteral(text)) = default {
            let value = text.value.to_str();
            if self.aliases[item.alias]
                .values
                .iter()
                .any(|known| known == value)
            {
                item.default = Some(value.to_owned());
            }
        }
        Some(index)
    }

    /// Record the aliases in a type expression; `quoted` is the range of the string it was
    /// parsed from, since a quoted use points at its real source range.
    fn annotation(&mut self, node: &Expr, quoted: Option<TextRange>) {
        match node {
            Expr::StringLiteral(item) => {
                if let Some(parsed) = parse_eval(item.value.to_str()) {
                    let range = quoted.unwrap_or_else(|| item.range());
                    self.annotation(parsed.expr(), Some(range));
                }
            }
            Expr::Name(_) | Expr::Attribute(_) => {
                self.reference(node, quoted.unwrap_or_else(|| node.range()));
            }
            Expr::Subscript(item) => {
                let parts = subscript_parts(&item.slice);
                let name = self.definitions.qualified(self.module, &item.value);
                let types = match name.as_deref() {
                    Some("typing.Literal" | "typing_extensions.Literal") => &[],
                    // The rest is metadata.
                    Some("typing.Annotated" | "typing_extensions.Annotated") => {
                        &parts[..parts.len().min(1)]
                    }
                    _ => parts,
                };
                self.annotations(types, quoted);
            }
            Expr::BinOp(item) if item.op == Operator::BitOr => {
                self.annotation(&item.left, quoted);
                self.annotation(&item.right, quoted);
            }
            Expr::List(item) => self.annotations(&item.elts, quoted),
            _ => {}
        }
    }

    fn annotations(&mut self, nodes: &[Expr], quoted: Option<TextRange>) {
        for node in nodes {
            self.annotation(node, quoted);
        }
    }

    fn reference(&mut self, node: &Expr, range: TextRange) {
        let alias = self
            .definitions
            .qualified(self.module, node)
            .and_then(|name| self.by_name.get(&name));
        let (Some(&alias), Some(root)) = (alias, root_name(node)) else {
            return;
        };
        let tree = self.parsed.module();
        let counts = self
            .counts
            .get_or_insert_with(|| BindingCounts::new(tree, Coverage::Full));
        // A second binding or a wildcard import can give the name another meaning.
        if counts.get(root) == 1 && counts.get("*") == 0 {
            self.found.push(Use {
                alias,
                default: None,
                returned: BTreeSet::new(),
                compared: BTreeSet::new(),
                module: self.module,
                range,
            });
        }
    }
}

fn direct_annotation(annotation: &Expr) -> bool {
    match annotation {
        Expr::Name(_) | Expr::Attribute(_) => true,
        Expr::StringLiteral(text) => {
            parse_eval(text.value.to_str()).is_some_and(|parsed| direct_annotation(parsed.expr()))
        }
        Expr::BinOp(node) if node.op == Operator::BitOr => {
            (node.left.is_none_literal_expr() && direct_annotation(&node.right))
                || (node.right.is_none_literal_expr() && direct_annotation(&node.left))
        }
        _ => false,
    }
}

struct Returns<'a> {
    values: &'a [String],
    found: &'a mut BTreeSet<String>,
}

impl<'a> Visitor<'a> for Returns<'_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::ClassDef(_) | Stmt::FunctionDef(_) => {}
            Stmt::Return(node) => {
                if let Some(Expr::StringLiteral(text)) = node.value.as_deref()
                    && let Some(value) = self
                        .values
                        .iter()
                        .find(|value| *value == text.value.to_str())
                {
                    self.found.insert(value.clone());
                }
            }
            _ => visitor::walk_stmt(self, stmt),
        }
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}

/// Comparisons on the annotated parameter itself, within its defining function.
struct Comparisons<'a> {
    name: &'a str,
    values: &'a [String],
    found: &'a mut BTreeSet<String>,
}

impl Comparisons<'_> {
    fn subject(&self, expr: &Expr) -> bool {
        matches!(expr, Expr::Name(name) if name.id == self.name)
    }

    fn literal(&mut self, expr: &Expr) {
        if let Expr::StringLiteral(text) = expr {
            let value = text.value.to_str();
            if self.values.iter().any(|known| known == value) {
                self.found.insert(value.to_owned());
            }
        }
    }

    /// One test covering the entire alias only checks the accepted vocabulary.
    /// Keep separate decisions independent, even when together they cover it.
    fn subset<'a>(&mut self, items: impl Iterator<Item = Option<&'a Expr>>) {
        let mut values = BTreeSet::new();
        for item in items {
            let Some(Expr::StringLiteral(text)) = item else {
                return;
            };
            let value = text.value.to_str();
            if !self.values.iter().any(|known| known == value) {
                return;
            }
            values.insert(value);
        }
        if values.len() < self.values.len() {
            self.found.extend(values.into_iter().map(str::to_owned));
        }
    }

    fn pattern(&mut self, pattern: &Pattern) {
        match pattern {
            Pattern::MatchValue(node) => self.literal(&node.value),
            Pattern::MatchOr(node) => self.subset(node.patterns.iter().map(|part| match part {
                Pattern::MatchValue(node) => Some(node.value.as_ref()),
                _ => None,
            })),
            _ => {}
        }
    }
}

impl<'a> Visitor<'a> for Comparisons<'_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::ClassDef(_) | Stmt::FunctionDef(_) => return,
            Stmt::Match(node) if self.subject(&node.subject) => {
                for case in &node.cases {
                    self.pattern(&case.pattern);
                }
            }
            _ => {}
        }
        visitor::walk_stmt(self, stmt);
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        if matches!(expr, Expr::Lambda(_)) {
            return;
        }
        if let Expr::Compare(node) = expr
            && let [left, right] = &*node.operands
        {
            match &*node.ops {
                [CmpOp::Eq | CmpOp::NotEq] if self.subject(left) => self.literal(right),
                [CmpOp::Eq | CmpOp::NotEq] if self.subject(right) => self.literal(left),
                [CmpOp::In | CmpOp::NotIn] if self.subject(left) => {
                    let values = match right {
                        Expr::Tuple(node) => &node.elts,
                        Expr::List(node) => &node.elts,
                        Expr::Set(node) => &node.elts,
                        _ => return visitor::walk_expr(self, expr),
                    };
                    self.subset(values.iter().map(Some));
                }
                _ => {}
            }
        }
        visitor::walk_expr(self, expr);
    }
}
