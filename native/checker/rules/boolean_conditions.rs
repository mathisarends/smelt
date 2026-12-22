use super::{Finding, RuleInput};
use crate::checker::analysis::dump::{dump_expr, sha256_hex};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{BoolOp, Expr, Stmt, UnaryOp};
use ruff_text_size::Ranged;
use serde_json::json;

pub const DEFAULT_TERMS: usize = 5;
pub const DEFAULT_NESTING: usize = 1;

pub enum Metric {
    Terms,
    Nesting,
}

pub fn check(input: &RuleInput<'_>, metric: Metric) -> Vec<Violation> {
    let (option, default, description, hint) = match metric {
        Metric::Terms => (
            "max_boolean_terms",
            DEFAULT_TERMS,
            "Too many terms in one condition",
            "Name a cohesive test or use an early exit. Preserve short-circuit evaluation.",
        ),
        Metric::Nesting => (
            "max_boolean_nesting",
            DEFAULT_NESTING,
            "Too many switches between `and` and `or` on one path",
            "Name the inner decision. Preserve grouping and the order in which operands run.",
        ),
    };
    let limit = input
        .contracts
        .threshold(&input.source.module, option, default);
    let mut conditions = Conditions::default();
    conditions.visit_body(&input.parsed.module().body);
    let source = &input.parsed.text.text;
    conditions
        .roots
        .into_iter()
        .filter_map(|root| {
            let size = measure(root, None);
            let actual = match metric {
                Metric::Terms => size.terms,
                Metric::Nesting => size.switches,
            };
            if actual <= limit {
                return None;
            }
            let (line, column) = input.place(root.start());
            let (end_line, end_column) = input.place(root.end());
            Some(input.violation(Finding {
                message: format!("{description} ({actual} > {limit})"),
                line,
                column,
                end_line: Some(end_line),
                end_column: Some(end_column),
                expected: json!({
                    "count": actual,
                    (option): limit,
                    "condition_edges": [sha256_hex(&dump_expr(source, root))],
                    "automatic_rewrite": false,
                }),
                hint: hint.to_owned(),
                fix: None,
            }))
        })
        .collect()
}

struct Size {
    terms: usize,
    switches: usize,
}

fn measure(expression: &Expr, parent: Option<BoolOp>) -> Size {
    match expression {
        Expr::UnaryOp(node) if node.op == UnaryOp::Not => measure(&node.operand, parent),
        Expr::BoolOp(node) => {
            let mut size = Size {
                terms: 0,
                switches: 0,
            };
            for value in &node.values {
                let child = measure(value, Some(node.op));
                size.terms += child.terms;
                size.switches = size.switches.max(child.switches);
            }
            size.switches += usize::from(parent.is_some_and(|op| op != node.op));
            size
        }
        _ => Size {
            terms: 1,
            switches: 0,
        },
    }
}

#[derive(Default)]
struct Conditions<'a> {
    roots: Vec<&'a Expr>,
    returns_bool: bool,
}

impl<'a> Visitor<'a> for Conditions<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let outer = self.returns_bool;
        match statement {
            Stmt::If(node) => {
                self.roots.push(&node.test);
                self.roots.extend(
                    node.elif_else_clauses
                        .iter()
                        .filter_map(|clause| clause.test.as_ref()),
                );
            }
            Stmt::While(node) => self.roots.push(&node.test),
            Stmt::Match(node) => self
                .roots
                .extend(node.cases.iter().filter_map(|case| case.guard.as_deref())),
            Stmt::FunctionDef(node) => {
                self.returns_bool = match node.returns.as_deref() {
                    Some(Expr::Name(name)) => name.id == "bool",
                    Some(Expr::StringLiteral(name)) => name.value.to_str() == "bool",
                    _ => false,
                };
            }
            Stmt::Return(node) if self.returns_bool => {
                if let Some(value) = node.value.as_deref() {
                    self.roots.push(return_condition(value));
                }
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
        self.returns_bool = outer;
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::If(node) = expression {
            self.roots.push(&node.test);
        }
        visitor::walk_expr(self, expression);
    }
}

fn return_condition(value: &Expr) -> &Expr {
    if let Expr::Call(call) = value
        && matches!(call.func.as_ref(), Expr::Name(name) if name.id == "bool")
        && call.arguments.keywords.is_empty()
        && let [argument] = call.arguments.args.as_ref()
    {
        return argument;
    }
    value
}
