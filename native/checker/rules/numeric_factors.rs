//! One vote per connected binary expression, grouped within a production module.
use super::{Finding, RuleInput};
use crate::checker::analysis::repr::{float_repr, int_repr};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Number, Operator, Stmt};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};

const MIN_EXPRESSIONS: usize = 3;

#[derive(Default)]
struct Factors<'a> {
    path: Vec<&'a str>,
    owner: Option<TextSize>,
    names: BTreeMap<TextSize, String>,
    groups: BTreeMap<String, Vec<Occurrence>>,
}

struct Occurrence {
    literal: TextSize,
    function: TextSize,
}

impl<'a> Visitor<'a> for Factors<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let outer = self.owner;
        match statement {
            Stmt::FunctionDef(function) => {
                self.path.push(function.name.as_str());
                self.owner = Some(function.name.start());
                self.visit_body(&function.body);
                self.path.pop();
            }
            Stmt::ClassDef(class) => {
                self.path.push(class.name.as_str());
                self.owner = None;
                self.visit_body(&class.body);
                self.path.pop();
            }
            _ => visitor::walk_stmt(self, statement),
        }
        self.owner = outer;
    }

    fn visit_annotation(&mut self, _: &'a Expr) {}

    fn visit_expr(&mut self, expression: &'a Expr) {
        let Some(function) = self.owner else { return };
        match expression {
            Expr::BinOp(_) => {
                let mut uses = BTreeMap::new();
                self.binary(expression, &mut uses);
                for (value, literal) in uses {
                    self.names
                        .entry(function)
                        .or_insert_with(|| self.path.join("."));
                    self.groups
                        .entry(value)
                        .or_default()
                        .push(Occurrence { literal, function });
                }
            }
            Expr::Lambda(_) => {}
            _ => visitor::walk_expr(self, expression),
        }
    }
}

impl<'a> Factors<'a> {
    // All adjacent binary operators belong to the same tree. A call or another
    // expression between them starts an independent calculation.
    fn binary(&mut self, expression: &'a Expr, uses: &mut BTreeMap<String, TextSize>) {
        let Expr::BinOp(node) = expression else {
            self.visit_expr(expression);
            return;
        };
        for operand in [&*node.left, &*node.right] {
            if matches!(node.op, Operator::Mult | Operator::Div | Operator::FloorDiv)
                && let Expr::NumberLiteral(number) = operand
                && let Some(value) = factor(&number.value)
            {
                uses.entry(value).or_insert(number.start());
            } else {
                self.binary(operand, uses);
            }
        }
    }
}

// Use decimal text to keep integers exact even for clients that parse JSON numbers as doubles.
fn factor(number: &Number) -> Option<String> {
    match number {
        Number::Int(value) if !matches!(value.as_u64(), Some(0..=2)) => {
            Some(int_repr(value).replace('_', ""))
        }
        Number::Float(value) if value.is_finite() && !matches!(*value, 0.0 | 1.0 | 2.0) => {
            Some(if value.fract() == 0.0 {
                format!("{value:.0}")
            } else {
                float_repr(*value)
            })
        }
        _ => None,
    }
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut factors = Factors::default();
    factors.visit_body(&input.parsed.module().body);
    let mut found = Vec::new();
    for (value, mut uses) in factors.groups {
        if uses.len() < MIN_EXPRESSIONS {
            continue;
        }
        let owners: BTreeSet<_> = uses.iter().map(|item| item.function).collect();
        if owners.len() < 2 {
            continue;
        }
        uses.sort_unstable_by_key(|item| item.literal);
        let (line, column) = input.place(uses[0].literal);
        let functions: Vec<_> = owners
            .iter()
            .map(|start| json!({"name": factors.names[start], "line": input.place(*start).0}))
            .collect();
        let locations: Vec<_> = uses
            .iter()
            .map(|item| {
                let (line, column) = input.place(item.literal);
                json!({"line": line, "column": column})
            })
            .collect();
        found.push(input.violation(Finding {
            message: format!("Factor {value} appears in {} expressions across {} functions", uses.len(), owners.len()),
            line, column, end_line: None, end_column: None,
            expected: json!({"value": value, "expression_count": uses.len(), "functions": functions, "locations": locations}),
            hint: "Review whether these calculations share a named constant or conversion helper. Preserve units, bounds and rounding.".to_owned(),
            fix: None,
        }));
    }
    found.sort_by_key(|finding| (finding.line, finding.column));
    found
}
