//! Syntax checks for expressions passed directly to calls.
use super::{Finding, RuleInput};
use crate::checker::analysis::unparse::unparse;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::cell::LazyCell;
use std::collections::HashSet;

const AGGREGATES: [&str; 6] = ["all", "any", "max", "min", "sorted", "sum"];
const CALLEE_PREVIEW: usize = 60;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let source = input.parsed.text.text.as_str();
    let mut found = Vec::new();
    let mut awaited = AwaitedArguments::default();
    if source.contains("await") {
        awaited.visit_body(&module.body);
    }
    let mut arguments = NamedValueArguments {
        source,
        found: Vec::new(),
    };
    arguments.visit_body(&module.body);
    // Only a keyword finding needs a safe local name.
    let reads = LazyCell::new(|| {
        let mut names = UsedNames::default();
        names.visit_body(&module.body);
        names.0
    });
    let suggestion = |keyword: Option<&str>| {
        keyword.is_some_and(|name| input.bindings.counts().get(name) == 0 && !reads.contains(name))
    };
    let bindings = LazyCell::new(|| input.bindings.unshadowed(&AGGREGATES));
    for argument in awaited.found {
        found.push(awaited_finding(
            input,
            &argument,
            suggestion(argument.keyword),
        ));
    }
    for argument in arguments.found {
        if let Some(name) = aggregate_name(argument.expression)
            && bindings
                .get(name)
                .and_then(|target| target.strip_prefix("builtins."))
                != Some(name)
        {
            continue;
        }
        found.push(if argument.expression.is_if_expr() {
            conditional_finding(input, &argument, suggestion(argument.keyword))
        } else {
            transformation_finding(input, &argument, suggestion(argument.keyword))
        });
    }
    found
}

/// One direct call argument, with its keyword if it has one.
struct Argument<'a> {
    call: &'a ExprCall,
    expression: &'a Expr,
    keyword: Option<&'a str>,
}

fn callee(source: &str, call: &ExprCall) -> String {
    let text = unparse(source, &call.func);
    if text.chars().count() > CALLEE_PREVIEW {
        let kept: String = text.chars().take(CALLEE_PREVIEW - 3).collect();
        return format!("{kept}...");
    }
    text
}

pub fn generator_unpacking(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut visitor = GeneratorUnpacking {
        input,
        found: Vec::new(),
    };
    visitor.visit_body(&input.parsed.module().body);
    visitor.found
}

struct GeneratorUnpacking<'a, 'b> {
    input: &'a RuleInput<'b>,
    found: Vec<Violation>,
}

impl<'a> Visitor<'a> for GeneratorUnpacking<'_, '_> {
    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression
            && let Some(finding) = unpacking_finding(self.input, call)
        {
            self.found.push(finding);
        }
        visitor::walk_expr(self, expression);
    }
}

fn unpacking_finding(input: &RuleInput<'_>, call: &ExprCall) -> Option<Violation> {
    let mut unpackings = call.arguments.args.iter().filter_map(|arg| match arg {
        Expr::Starred(star) if matches!(*star.value, Expr::Generator(_)) => {
            Some(input.place(star.start()))
        }
        _ => None,
    });
    let (line, column) = unpackings.next()?;
    let additional: Vec<_> = unpackings
        .map(|(line, column)| json!({"line": line, "column": column}))
        .collect();
    let name = callee(&input.parsed.text.text, call);
    Some(input.violation(Finding {
        message: format!("{name}() unpacks a generator expression into positional arguments"),
        line,
        column,
        end_line: Some(line),
        end_column: Some(column + 1),
        expected: json!({
            "call": name,
            "additional_unpackings": additional,
            "automatic_rewrite": false,
        }),
        hint: "Name the inputs and pass `*items` or use a loop for a collection operation. Preserve evaluation order and concurrency.".to_owned(),
        fix: None,
    }))
}

fn awaited_finding(input: &RuleInput<'_>, argument: &Argument<'_>, suggest: bool) -> Violation {
    let source = input.parsed.text.text.as_str();
    let name = callee(source, argument.call);
    let keyword = argument.keyword.filter(|_| suggest);
    let hint = keyword.map_or_else(
        || {
            "Assign the awaited result to a named local variable before the call and pass that variable."
                .to_owned()
        },
        |variable| {
            format!(
                "Assign `{variable} = {}` before the call and pass `{variable}={variable}`.",
                unparse(source, argument.expression)
            )
        },
    );
    let Expr::Await(awaited) = argument.expression else {
        unreachable!("awaited arguments hold await expressions");
    };
    let (line, column) = input.place(awaited.start());
    let (end_line, end_column) = input.place(awaited.end());
    input.violation(Finding {
        message: format!("name the awaited result before passing it to {name}()"),
        line,
        column,
        end_line: Some(end_line),
        end_column: Some(end_column),
        expected: json!({
            "kind": "await",
            "call": name,
            "argument": argument.keyword,
            "awaited": unparse(source, &awaited.value),
            "suggested_variable": keyword,
            "automatic_rewrite": false,
        }),
        hint,
        fix: None,
    })
}

fn aggregate_name(expression: &Expr) -> Option<&str> {
    let Expr::Call(call) = expression else {
        return None;
    };
    match call.func.as_ref() {
        Expr::Name(name) => Some(name.id.as_str()),
        _ => None,
    }
}

fn comprehension_kind(expression: &Expr) -> &'static str {
    match expression {
        Expr::ListComp(_) => "ListComp",
        Expr::SetComp(_) => "SetComp",
        Expr::DictComp(_) => "DictComp",
        _ => "GeneratorExp",
    }
}

fn transformation_finding(
    input: &RuleInput<'_>,
    argument: &Argument<'_>,
    suggest: bool,
) -> Violation {
    let expression = argument.expression;
    let keyword = argument.keyword.filter(|_| suggest);
    let name = callee(input.parsed.text.text.as_str(), argument.call);
    let aggregate = aggregate_name(expression);
    let subject = aggregate.map_or_else(
        || "the comprehension".to_owned(),
        |aggregate| format!("the {aggregate}() result"),
    );
    let hint = binding_hint(&subject, keyword);
    let (line, column) = input.place(expression.start());
    let (end_line, end_column) = input.place(expression.end());
    input.violation(Finding {
        message: format!("Name the collection transformation before passing it to {name}()"),
        line,
        column,
        end_line: Some(end_line),
        end_column: Some(end_column),
        expected: json!({
            "kind": if aggregate.is_some() { "aggregate" } else { "comprehension" },
            "call": name,
            "argument": argument.keyword,
            "comprehension_kind": comprehension_kind(expression),
            "aggregate": aggregate,
            "suggested_variable": keyword,
            "automatic_rewrite": false,
        }),
        hint,
        fix: None,
    })
}

fn binding_hint(subject: &str, keyword: Option<&str>) -> String {
    keyword.map_or_else(
        || {
            format!(
                "Assign {subject} to a named local variable before the call and pass that variable; preserve evaluation order."
            )
        },
        |variable| {
            format!(
                "Assign {subject} to `{variable}` before the call and pass `{variable}={variable}`; preserve evaluation order."
            )
        },
    )
}

fn conditional_finding(input: &RuleInput<'_>, argument: &Argument<'_>, suggest: bool) -> Violation {
    let expression = argument.expression;
    let keyword = argument.keyword.filter(|_| suggest);
    let name = callee(input.parsed.text.text.as_str(), argument.call);
    let (line, column) = input.place(expression.start());
    let (end_line, end_column) = input.place(expression.end());
    input.violation(Finding {
        message: format!("Name the conditional value before passing it to {name}()"),
        line,
        column,
        end_line: Some(end_line),
        end_column: Some(end_column),
        expected: json!({
            "kind": "conditional",
            "call": name,
            "argument": argument.keyword,
            "lines": end_line - line + 1,
            "suggested_variable": keyword,
            "automatic_rewrite": false,
        }),
        hint: binding_hint("the conditional expression", keyword),
        fix: None,
    })
}

fn is_conditional_scope(expression: &Expr) -> bool {
    matches!(
        expression,
        Expr::If(_)
            | Expr::BoolOp(_)
            | Expr::Lambda(_)
            | Expr::ListComp(_)
            | Expr::SetComp(_)
            | Expr::DictComp(_)
            | Expr::Generator(_)
    )
}

#[derive(Default)]
struct UsedNames<'a>(HashSet<&'a str>);

impl<'a> Visitor<'a> for UsedNames<'a> {
    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Name(name) = expression {
            self.0.insert(name.id.as_str());
        }
        visitor::walk_expr(self, expression);
    }
}

#[derive(Default)]
struct AwaitedArguments<'a> {
    conditional: bool,
    found: Vec<Argument<'a>>,
}

impl<'a> Visitor<'a> for AwaitedArguments<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let outer = std::mem::replace(&mut self.conditional, false);
        if let Stmt::While(node) = statement {
            self.conditional = true;
            self.visit_expr(&node.test);
            self.conditional = false;
            self.visit_body(&node.body);
            self.visit_body(&node.orelse);
        } else {
            visitor::walk_stmt(self, statement);
        }
        self.conditional = outer;
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression
            && !self.conditional
        {
            for argument in &call.arguments.args {
                if argument.is_await_expr() {
                    self.found.push(Argument {
                        call,
                        expression: argument,
                        keyword: None,
                    });
                }
            }
            for keyword in &call.arguments.keywords {
                if let Some(name) = &keyword.arg
                    && keyword.value.is_await_expr()
                {
                    self.found.push(Argument {
                        call,
                        expression: &keyword.value,
                        keyword: Some(name.as_str()),
                    });
                }
            }
        }
        let outer = self.conditional;
        self.conditional |= is_conditional_scope(expression);
        visitor::walk_expr(self, expression);
        self.conditional = outer;
    }
}

struct NamedValueArguments<'a, 'b> {
    source: &'b str,
    found: Vec<Argument<'a>>,
}

impl NamedValueArguments<'_, '_> {
    fn is_extractable(&self, node: &Expr) -> bool {
        matches!(
            node,
            Expr::ListComp(_) | Expr::SetComp(_) | Expr::DictComp(_)
        ) || self.is_aggregate_reduction(node)
            || self.is_multiline_conditional(node)
    }

    /// The formatter keeps a conditional expression on one line when it fits.
    fn is_multiline_conditional(&self, node: &Expr) -> bool {
        node.is_if_expr() && self.source[node.range()].contains(['\n', '\r'])
    }

    fn is_aggregate_reduction(&self, node: &Expr) -> bool {
        let Expr::Call(call) = node else {
            return false;
        };
        let Expr::Name(function) = call.func.as_ref() else {
            return false;
        };
        if !AGGREGATES.contains(&function.id.as_str()) {
            return false;
        }
        let Some(Expr::Generator(generator)) = call.arguments.args.first() else {
            return false;
        };
        !call.arguments.args.iter().any(Expr::is_starred_expr)
            && !call
                .arguments
                .keywords
                .iter()
                .any(|keyword| keyword.arg.is_none())
            && !generator.generators.iter().any(|item| item.is_async)
    }
}

impl<'a> Visitor<'a> for NamedValueArguments<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::While(node) => {
                self.visit_body(&node.body);
                self.visit_body(&node.orelse);
            }
            Stmt::Assert(node) => self.visit_expr(&node.test),
            other => visitor::walk_stmt(self, other),
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if is_conditional_scope(expression) {
            return;
        }
        if let Expr::Compare(node) = expression
            && node.ops.len() > 1
        {
            return;
        }
        if let Expr::Call(call) = expression {
            for argument in &call.arguments.args {
                if self.is_extractable(argument) {
                    self.found.push(Argument {
                        call,
                        expression: argument,
                        keyword: None,
                    });
                }
            }
            for keyword in &call.arguments.keywords {
                if let Some(name) = &keyword.arg
                    && self.is_extractable(&keyword.value)
                {
                    self.found.push(Argument {
                        call,
                        expression: &keyword.value,
                        keyword: Some(name.as_str()),
                    });
                }
            }
        }
        visitor::walk_expr(self, expression);
    }
}
