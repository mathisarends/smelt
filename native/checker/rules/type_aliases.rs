//! typing/prefer-type-statement: assigned type aliases on a Python 3.12+ target.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::qualified_name;
use crate::checker::analysis::edits::fix;
use crate::checker::analysis::nodes::{names_in, subscript_parts};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, ExprSubscript, ModModule, Operator, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

const TYPE_STATEMENT: (u64, u64) = (3, 12);
const TYPING_MODULES: [&str; 2] = ["typing", "typing_extensions"];
const FORMS: [&str; 5] = ["Annotated", "Callable", "Literal", "Optional", "Union"];
const TYPE_VARIABLES: [&str; 3] = ["ParamSpec", "TypeVar", "TypeVarTuple"];
/// Functions that treat a `type` alias differently from the type it stands for.
const INTROSPECTION: [&str; 4] = [
    "builtins.isinstance",
    "builtins.issubclass",
    "get_args",
    "get_origin",
];
/// `Field()` arguments that Pydantic ignores inside a `type` alias.
const FIELD_ONLY: [&str; 13] = [
    "alias",
    "default",
    "default_factory",
    "deprecated",
    "exclude",
    "frozen",
    "init",
    "init_var",
    "kw_only",
    "repr",
    "serialization_alias",
    "validate_default",
    "validation_alias",
];
const HINT: &str = "Declare the alias with a type statement. Check code that reads the alias at run time and generated JSON schemas, where Pydantic may publish the alias name under $defs and replace field constraints with a $ref. If a published schema would change, keep the assignment with a reasoned suppression.";

type Bindings = HashMap<String, String>;

struct Candidate<'a> {
    name: &'a str,
    statement: &'a Stmt,
    value: &'a Expr,
    form: &'static str,
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let target = input.targets.for_path(&input.source.absolute);
    if target
        .minimum
        .is_none_or(|minimum| minimum < TYPE_STATEMENT)
    {
        return Vec::new();
    }
    let module = input.parsed.module();
    let bindings = input.bindings.unshadowed(&["isinstance", "issubclass"]);
    let candidates: Vec<Candidate<'_>> = module
        .body
        .iter()
        .filter_map(|statement| {
            let (name, value) = assignment(statement)?;
            let form = type_form(value, &bindings)?;
            Some(Candidate {
                name,
                statement,
                value,
                form,
            })
        })
        .collect();
    if candidates.is_empty() {
        return Vec::new();
    }
    let counts = input.bindings.counts();
    let variables = type_variables(module, &bindings);
    let runtime = runtime_uses(module, &bindings);
    candidates
        .iter()
        .filter(|alias| {
            counts.get(alias.name) == 1
                && !runtime.contains(alias.name)
                && !needs_assignment(alias.value, &bindings)
                && !is_generic(alias.value, &variables, &bindings)
        })
        .map(|alias| {
            let (line, column) = input.place(alias.statement.start());
            let start = usize::from(alias.statement.start());
            input.violation(Finding {
                message: format!("type alias {} is a plain assignment", alias.name),
                line,
                column,
                end_line: None,
                end_column: None,
                expected: json!({
                    "alias": alias.name,
                    "form": alias.form,
                    "python": target.to_json(),
                }),
                hint: HINT.to_owned(),
                fix: Some(fix(
                    if pydantic_metadata(alias.value, &bindings) {
                        "display"
                    } else {
                        "unsafe"
                    },
                    &format!("Declare {} with a type statement", alias.name),
                    vec![input.parsed.text.insert(start, "type ")],
                )),
            })
        })
        .collect()
}

fn assignment(statement: &Stmt) -> Option<(&str, &Expr)> {
    let Stmt::Assign(node) = statement else {
        return None;
    };
    let [Expr::Name(target)] = node.targets.as_slice() else {
        return None;
    };
    Some((target.id.as_str(), &node.value))
}

/// The construct that makes `value` a type and nothing else.
fn type_form(value: &Expr, bindings: &Bindings) -> Option<&'static str> {
    match value {
        Expr::Subscript(node) => typing_form(node, bindings),
        Expr::BinOp(node) if node.op == Operator::BitOr => [&node.left, &node.right]
            .into_iter()
            .any(|side| side.is_none_literal_expr() || type_form(side, bindings).is_some())
            .then_some("Union"),
        _ => None,
    }
}

fn typing_form(node: &ExprSubscript, bindings: &Bindings) -> Option<&'static str> {
    let name = qualified_name(&node.value, bindings)?;
    if name == "collections.abc.Callable" {
        return Some("Callable");
    }
    let member = typing_member(&name)?;
    FORMS.into_iter().find(|form| *form == member)
}

fn typing_member(name: &str) -> Option<&str> {
    let (module, member) = name.rsplit_once('.')?;
    TYPING_MODULES.contains(&module).then_some(member)
}

/// Whether the metadata of an `Annotated` alias stops working in a `type` statement.
fn needs_assignment(value: &Expr, bindings: &Bindings) -> bool {
    let Expr::Subscript(node) = value else {
        return false;
    };
    typing_form(node, bindings) == Some("Annotated")
        && subscript_parts(&node.slice)
            .iter()
            .skip(1)
            .filter_map(Expr::as_call_expr)
            .any(|call| is_field_only(call, bindings) || is_typer(call, bindings))
}

fn pydantic_metadata(value: &Expr, bindings: &Bindings) -> bool {
    let Expr::Subscript(node) = value else {
        return false;
    };
    typing_form(node, bindings) == Some("Annotated")
        && subscript_parts(&node.slice)
            .iter()
            .skip(1)
            .filter_map(Expr::as_call_expr)
            .any(|call| is_field(call, bindings))
}

fn is_field(call: &ExprCall, bindings: &Bindings) -> bool {
    qualified_name(&call.func, bindings)
        .is_some_and(|name| name == "pydantic.Field" || name == "pydantic.fields.Field")
}

fn is_field_only(call: &ExprCall, bindings: &Bindings) -> bool {
    let has_default = call
        .arguments
        .args
        .iter()
        .any(|argument| !argument.is_ellipsis_literal_expr());
    is_field(call, bindings)
        && (has_default
            || call.arguments.keywords.iter().any(|keyword| {
                keyword
                    .arg
                    .as_ref()
                    .is_none_or(|name| FIELD_ONLY.contains(&name.as_str()))
            }))
}

/// Typer reads parameter annotations itself and does not look inside a `type` alias.
fn is_typer(call: &ExprCall, bindings: &Bindings) -> bool {
    qualified_name(&call.func, bindings).is_some_and(|name| name.starts_with("typer."))
}

/// Names assigned from `TypeVar(...)` and its relatives.
fn type_variables<'a>(module: &'a ModModule, bindings: &Bindings) -> HashSet<&'a str> {
    module
        .body
        .iter()
        .filter_map(|statement| {
            let (name, value) = assignment(statement)?;
            let function = qualified_name(&value.as_call_expr()?.func, bindings)?;
            TYPE_VARIABLES
                .contains(&typing_member(&function)?)
                .then_some(name)
        })
        .collect()
}

/// A generic alias also has to declare its type parameters, so it is left out.
fn is_generic(value: &Expr, variables: &HashSet<&str>, bindings: &Bindings) -> bool {
    names_in(value).into_iter().any(|name| {
        variables.contains(name)
            || bindings
                .get(name)
                .is_some_and(|target| typing_member(target) == Some("AnyStr"))
    })
}

/// Names that the module calls, subclasses, inspects or reads attributes of.
fn runtime_uses<'a>(module: &'a ModModule, bindings: &'a Bindings) -> HashSet<&'a str> {
    let mut uses = RuntimeUses {
        bindings,
        names: HashSet::new(),
    };
    uses.visit_body(&module.body);
    uses.names
}

struct RuntimeUses<'a> {
    bindings: &'a Bindings,
    names: HashSet<&'a str>,
}

impl<'a> RuntimeUses<'a> {
    fn add(&mut self, expression: &'a Expr) {
        if let Expr::Name(name) = expression {
            self.names.insert(name.id.as_str());
        }
    }

    fn call(&mut self, call: &'a ExprCall) {
        self.add(&call.func);
        let name = qualified_name(&call.func, self.bindings);
        let member = name.as_deref().and_then(typing_member);
        let inspects = member
            .or(name.as_deref())
            .is_some_and(|function| INTROSPECTION.contains(&function));
        for (index, argument) in call.arguments.args.iter().enumerate() {
            if inspects {
                self.names.extend(names_in(argument));
            } else if !matches!(
                (member, index),
                (Some("cast"), 0) | (Some("assert_type"), 1)
            ) {
                // A helper can inspect the alias itself, even in Annotated metadata.
                self.add(argument);
            }
        }
        for keyword in &call.arguments.keywords {
            self.add(&keyword.value);
        }
    }
}

impl<'a> Visitor<'a> for RuntimeUses<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if let Stmt::ClassDef(node) = statement {
            node.bases().iter().for_each(|base| self.add(base));
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Attribute(node) => self.add(&node.value),
            Expr::Call(node) => self.call(node),
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }
}
