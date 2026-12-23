//! typing/redundant-optional-collection: parameters where None only means an empty collection.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{
    BindingCounts, Names, import_bindings, qualified_name, unshadowed_bindings,
};
use crate::checker::analysis::nodes::{parse_eval, subscript_parts};
use crate::checker::analysis::repr::str_repr;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    BoolOp, CmpOp, Expr, ExprCall, ExprContext, ExprIf, Operator, Stmt, StmtClassDef,
    StmtFunctionDef, UnaryOp,
};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashMap;

/// Builtins that the recognized forms use.
const BUILTINS: [&str; 9] = [
    "classmethod",
    "dict",
    "frozenset",
    "list",
    "object",
    "set",
    "sorted",
    "staticmethod",
    "tuple",
];
/// Decorators that do not read the signature.
const TRANSPARENT_DECORATORS: [&str; 4] = [
    "builtins.classmethod",
    "builtins.staticmethod",
    "contextlib.asynccontextmanager",
    "contextlib.contextmanager",
];
/// Bases that declare no signature of their own.
const PLAIN_BASES: [&str; 6] = [
    "abc.ABC",
    "builtins.object",
    "typing.Generic",
    "typing.Protocol",
    "typing_extensions.Generic",
    "typing_extensions.Protocol",
];
const CONSTRUCTORS: [&str; 2] = ["__init__", "__new__"];
const MUTATORS: [&str; 18] = [
    "add",
    "append",
    "clear",
    "difference_update",
    "discard",
    "extend",
    "insert",
    "intersection_update",
    "pop",
    "popitem",
    "remove",
    "reverse",
    "setdefault",
    "sort",
    "symmetric_difference_update",
    "update",
    "__delitem__",
    "__setitem__",
];

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let forms = Forms {
        imports: import_bindings(module, &input.source.module, input.source.is_package),
        stable: unshadowed_bindings(&input.parsed.text.text, module, &BUILTINS),
    };
    let mut functions = Functions::default();
    functions.visit_body(&module.body);
    let mut found = Vec::new();
    for function in functions.found {
        if !forms.owns_signature(&function) {
            continue;
        }
        for item in function.node.parameters.iter_non_variadic_params() {
            let name = item.parameter.name.as_str();
            let Some(collection) = item
                .parameter
                .annotation()
                .filter(|_| matches!(item.default.as_deref(), Some(Expr::NoneLiteral(_))))
                .and_then(|annotation| forms.optional_collection(annotation))
            else {
                continue;
            };
            if !forms.always_normalizes(&function.node.body, name) {
                continue;
            }
            let (line, column) = input.place(item.parameter.start());
            found.push(input.violation(Finding {
                message: format!(
                    "parameter {} accepts None only to replace it with an empty collection",
                    str_repr(name)
                ),
                line,
                column,
                end_line: None,
                end_column: None,
                expected: json!({
                    "parameter": name,
                    "scope": function.scope,
                    "annotation": collection.annotation(),
                    "default": collection.default(),
                }),
                hint: collection.hint(),
                fix: None,
            }));
        }
    }
    found
}

#[derive(Clone, Copy)]
enum Kind {
    Sequence,
    Mapping,
    Set,
}

/// What an optional annotation holds besides None.
#[derive(Clone, Copy)]
struct Collection {
    kind: Kind,
    /// Whether the annotated type can be changed in place.
    mutable: bool,
}

impl Collection {
    fn of(name: &str) -> Option<Self> {
        let (kind, mutable) = match name {
            "builtins.list"
            | "typing.List"
            | "collections.abc.MutableSequence"
            | "typing.MutableSequence" => (Kind::Sequence, true),
            "builtins.tuple"
            | "typing.Tuple"
            | "collections.abc.Sequence"
            | "typing.Sequence"
            | "collections.abc.Collection"
            | "typing.Collection"
            | "collections.abc.Iterable"
            | "typing.Iterable" => (Kind::Sequence, false),
            "builtins.dict"
            | "typing.Dict"
            | "collections.abc.MutableMapping"
            | "typing.MutableMapping" => (Kind::Mapping, true),
            "collections.abc.Mapping" | "typing.Mapping" => (Kind::Mapping, false),
            "builtins.set" | "typing.Set" | "collections.abc.MutableSet" | "typing.MutableSet" => {
                (Kind::Set, true)
            }
            "builtins.frozenset"
            | "typing.FrozenSet"
            | "collections.abc.Set"
            | "typing.AbstractSet" => (Kind::Set, false),
            _ => return None,
        };
        Some(Self { kind, mutable })
    }

    /// The read-only type to annotate instead of a mutable one.
    fn annotation(self) -> Option<&'static str> {
        self.mutable.then_some(match self.kind {
            Kind::Sequence => "Sequence",
            Kind::Mapping => "Mapping",
            Kind::Set => "collections.abc.Set",
        })
    }

    fn default(self) -> &'static str {
        match self.kind {
            Kind::Sequence => "()",
            Kind::Mapping => "{}",
            Kind::Set => "frozenset()",
        }
    }

    fn hint(self) -> String {
        let default = self.default();
        let change = match self.annotation() {
            Some(annotation) => format!(
                "Annotate it as {annotation}[...] with the default {default}. Copy it where it is stored as a mutable collection."
            ),
            None => format!("Remove None from the annotation and use the default {default}."),
        };
        format!(
            "Keep None if a caller or Protocol requires it. Otherwise update callers and fields that forward None. {change}"
        )
    }
}

struct Function<'a> {
    node: &'a StmtFunctionDef,
    class: Option<&'a StmtClassDef>,
    scope: String,
}

/// Every function with its class and its dotted scope.
#[derive(Default)]
struct Functions<'a> {
    names: Vec<&'a str>,
    class: Option<&'a StmtClassDef>,
    found: Vec<Function<'a>>,
}

impl<'a> Visitor<'a> for Functions<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let outer = self.class;
        match statement {
            Stmt::FunctionDef(node) => {
                self.names.push(node.name.as_str());
                self.found.push(Function {
                    node,
                    class: outer,
                    scope: self.names.join("."),
                });
                self.class = None;
                self.visit_body(&node.body);
                self.names.pop();
            }
            Stmt::ClassDef(node) => {
                self.names.push(node.name.as_str());
                self.class = Some(node);
                self.visit_body(&node.body);
                self.names.pop();
            }
            _ => visitor::walk_stmt(self, statement),
        }
        self.class = outer;
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}

#[derive(Default)]
struct Members {
    none: bool,
    other: bool,
    collection: Option<Collection>,
}

/// The names of one module, and the forms that replace None with an empty collection.
struct Forms<'a> {
    /// Every import, also those that only annotations use.
    imports: Names<'a>,
    /// Module-level imports and builtins that nothing rebinds.
    stable: HashMap<String, String>,
}

impl Forms<'_> {
    /// Whether nothing outside the function reads or fixes its parameter types.
    fn owns_signature(&self, function: &Function<'_>) -> bool {
        if function.class.is_some() && function.node.name.as_str() == "__call__" {
            return false;
        }
        let transparent = function.node.decorator_list.iter().all(|decorator| {
            qualified_name(&decorator.expression, &self.stable)
                .is_some_and(|name| TRANSPARENT_DECORATORS.contains(&name.as_str()))
        });
        let inherited = !CONSTRUCTORS.contains(&function.node.name.as_str())
            && function.class.is_some_and(|class| {
                class.bases().iter().any(|base| {
                    let base = base.as_subscript_expr().map_or(base, |item| &item.value);
                    qualified_name(base, &self.stable)
                        .is_none_or(|name| !PLAIN_BASES.contains(&name.as_str()))
                })
            });
        transparent && !inherited
    }

    /// The collection in `annotation` when it holds only collections and None.
    fn optional_collection(&self, annotation: &Expr) -> Option<Collection> {
        let mut members = Members::default();
        self.collect_members(annotation, &mut members);
        members
            .collection
            .filter(|_| members.none && !members.other)
    }

    fn collect_members(&self, annotation: &Expr, members: &mut Members) {
        match annotation {
            Expr::NoneLiteral(_) => members.none = true,
            Expr::BinOp(union) if union.op == Operator::BitOr => {
                self.collect_members(&union.left, members);
                self.collect_members(&union.right, members);
            }
            Expr::StringLiteral(text) => match parse_eval(text.value.to_str()) {
                Some(parsed) => self.collect_members(parsed.expr(), members),
                None => members.other = true,
            },
            Expr::Subscript(item) => match self.type_name(&item.value).as_deref() {
                Some("typing.Optional" | "typing_extensions.Optional") => {
                    members.none = true;
                    self.collect_members(&item.slice, members);
                }
                Some("typing.Union" | "typing_extensions.Union") => {
                    for part in subscript_parts(&item.slice) {
                        self.collect_members(part, members);
                    }
                }
                name => members.add(name.and_then(Collection::of)),
            },
            other => members.add(self.type_name(other).as_deref().and_then(Collection::of)),
        }
    }

    fn type_name(&self, expression: &Expr) -> Option<String> {
        qualified_name(expression, &self.imports)
            .or_else(|| qualified_name(expression, &self.stable))
    }

    /// Whether every use of the parameter `name` treats None as an empty collection.
    fn always_normalizes(&self, body: &[Stmt], name: &str) -> bool {
        let mut names = vec![name];
        let mut normalized = false;
        for (index, statement) in body.iter().enumerate() {
            if let Some(shared) = self.rebinding(statement, name) {
                return !shared || !changes_in_place(&body[index + 1..], &names);
            }
            if BindingCounts::of_statements([statement]).get(name) > 0 {
                return false;
            }
            let uses = self.uses(name, |uses| uses.visit_stmt(statement));
            if uses.other {
                return false;
            }
            normalized |= uses.normalized;
            names.extend(uses.aliases);
        }
        normalized && (names.len() == 1 || !changes_in_place(body, &names[1..]))
    }

    /// Whether `statement` replaces the parameter itself, and whether a passed
    /// collection stays shared with the caller afterwards.
    fn rebinding(&self, statement: &Stmt, name: &str) -> Option<bool> {
        if let Stmt::If(node) = statement {
            let [only] = node.body.as_slice() else {
                return None;
            };
            let (target, value) = assignment(only)?;
            return (node.elif_else_clauses.is_empty()
                && target == name
                && self.is_empty(value)
                && tests_absence(&node.test, name) == Some(true))
            .then_some(true);
        }
        let (target, value) = assignment(statement)?;
        if target != name {
            return None;
        }
        let uses = self.uses(name, |uses| uses.visit_expr(value));
        (uses.normalized && !uses.other).then(|| self.normalizes(value, name) == Some(true))
    }

    fn uses<'n, 'a>(
        &'n self,
        name: &'n str,
        visit: impl FnOnce(&mut Uses<'n, 'a>),
    ) -> Uses<'n, 'a> {
        let mut uses = Uses {
            forms: self,
            name,
            aliases: Vec::new(),
            normalized: false,
            other: false,
        };
        visit(&mut uses);
        uses
    }

    /// Whether `expression` replaces None in `name` with an empty collection, and
    /// whether a passed collection comes out as the same object.
    fn normalizes(&self, expression: &Expr, name: &str) -> Option<bool> {
        match expression {
            Expr::BoolOp(node) if node.op == BoolOp::Or => match node.values.as_slice() {
                [value, fallback] if is_name(value, name) && self.is_empty(fallback) => Some(true),
                _ => None,
            },
            Expr::If(node) => self.conditional(node, name),
            _ => None,
        }
    }

    fn conditional(&self, node: &ExprIf, name: &str) -> Option<bool> {
        let (value, fallback) = if tests_absence(&node.test, name)? {
            (&node.orelse, &node.body)
        } else {
            (&node.body, &node.orelse)
        };
        if !self.is_empty(fallback) {
            return None;
        }
        if is_name(value, name) {
            return Some(true);
        }
        let copy = value.as_call_expr()?;
        (self.is_collection_builtin(copy)
            && copy.arguments.keywords.is_empty()
            && matches!(&*copy.arguments.args, [only] if is_name(only, name)))
        .then_some(false)
    }

    fn is_empty(&self, expression: &Expr) -> bool {
        match expression {
            Expr::List(node) => node.elts.is_empty(),
            Expr::Tuple(node) => node.elts.is_empty(),
            Expr::Dict(node) => node.items.is_empty(),
            Expr::Call(node) => node.arguments.is_empty() && self.is_collection_builtin(node),
            _ => false,
        }
    }

    fn is_collection_builtin(&self, call: &ExprCall) -> bool {
        matches!(
            qualified_name(&call.func, &self.stable).as_deref(),
            Some(
                "builtins.dict"
                    | "builtins.frozenset"
                    | "builtins.list"
                    | "builtins.set"
                    | "builtins.sorted"
                    | "builtins.tuple"
            )
        )
    }
}

impl Members {
    fn add(&mut self, collection: Option<Collection>) {
        match collection {
            Some(collection) => {
                self.collection.get_or_insert(collection);
            }
            None => self.other = true,
        }
    }
}

/// How one parameter is read, also inside nested functions.
struct Uses<'n, 'a> {
    forms: &'n Forms<'n>,
    name: &'n str,
    /// Local names for the caller's own collection, as in `names = columns or []`.
    aliases: Vec<&'a str>,
    normalized: bool,
    other: bool,
}

impl<'a> Uses<'_, 'a> {
    fn assign(&mut self, target: &'a str, value: &Expr) {
        if self.forms.normalizes(value, self.name) == Some(true) {
            self.aliases.push(target);
        }
    }
}

impl<'a> Visitor<'a> for Uses<'_, 'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Some((target, value)) = assignment(statement) {
            self.assign(target, value);
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Named(node) = expression
            && let Some(target) = node.target.as_name_expr()
        {
            self.assign(target.id.as_str(), &node.value);
        }
        if self.forms.normalizes(expression, self.name).is_some() {
            self.normalized = true;
            return;
        }
        if is_name(expression, self.name) {
            self.other = true;
        }
        visitor::walk_expr(self, expression);
    }
}

/// Whether one of `names` is changed in place, so that a caller can see it.
fn changes_in_place(body: &[Stmt], names: &[&str]) -> bool {
    let mut changes = Changes {
        names,
        found: false,
    };
    changes.visit_body(body);
    changes.found
}

struct Changes<'n> {
    names: &'n [&'n str],
    found: bool,
}

impl Changes<'_> {
    fn is_tracked(&self, expression: &Expr) -> bool {
        self.names.iter().any(|name| is_name(expression, name))
    }
}

impl<'a> Visitor<'a> for Changes<'_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Stmt::AugAssign(node) = statement
            && self.is_tracked(&node.target)
        {
            self.found = true;
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        let changed = match expression {
            Expr::Subscript(node) => node.ctx != ExprContext::Load && self.is_tracked(&node.value),
            Expr::Attribute(node) => {
                MUTATORS.contains(&node.attr.as_str()) && self.is_tracked(&node.value)
            }
            _ => false,
        };
        self.found |= changed;
        visitor::walk_expr(self, expression);
    }
}

/// The single name a statement assigns, with its value.
fn assignment(statement: &Stmt) -> Option<(&str, &Expr)> {
    let (target, value) = match statement {
        Stmt::Assign(node) => match node.targets.as_slice() {
            [target] => (target, node.value.as_ref()),
            _ => return None,
        },
        Stmt::AnnAssign(node) => (node.target.as_ref(), node.value.as_deref()?),
        _ => return None,
    };
    Some((target.as_name_expr()?.id.as_str(), value))
}

/// Whether a condition holds for a missing `name` (true) or for a passed one (false).
fn tests_absence(test: &Expr, name: &str) -> Option<bool> {
    match test {
        Expr::Name(_) => is_name(test, name).then_some(false),
        Expr::UnaryOp(node) if node.op == UnaryOp::Not => {
            is_name(&node.operand, name).then_some(true)
        }
        Expr::Compare(node)
            if node
                .operands
                .first()
                .is_some_and(|left| is_name(left, name)) =>
        {
            match (&*node.ops, node.comparators()) {
                ([CmpOp::Is], [Expr::NoneLiteral(_)]) => Some(true),
                ([CmpOp::IsNot], [Expr::NoneLiteral(_)]) => Some(false),
                _ => None,
            }
        }
        _ => None,
    }
}

fn is_name(expression: &Expr, name: &str) -> bool {
    expression
        .as_name_expr()
        .is_some_and(|node| node.id.as_str() == name)
}
