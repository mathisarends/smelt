//! One hint per inline contract shared by distinct functions of a module.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{BindingCounts, Coverage, typing_bindings, typing_name};
use crate::checker::analysis::dump::dump_expr;
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::BTreeMap;

struct Rebound<'a, 'b> {
    counts: &'b BindingCounts<'a>,
    found: bool,
}
impl<'a> Visitor<'a> for Rebound<'a, '_> {
    fn visit_expr(&mut self, expr: &'a Expr) {
        if let Expr::Name(name) = expr
            && self.counts.get(name.id.as_str()) > 1
        {
            self.found = true;
        }
        visitor::walk_expr(self, expr);
    }
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let source = &input.parsed.text.text;
    if !source.contains("typing") {
        return Vec::new();
    }
    let module = input.parsed.module();
    let typing = typing_bindings(module);
    let counts = BindingCounts::new(module, Coverage::Full);
    let mut groups = BTreeMap::new();
    for statement in walk_statements(module) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        if function
            .decorator_list
            .iter()
            .any(|d| typing_name(&d.expression, &typing) == Some("overload"))
        {
            continue;
        }
        let params = &function.parameters;
        for param in params
            .posonlyargs
            .iter()
            .chain(&params.args)
            .chain(&params.kwonlyargs)
        {
            let Some(Expr::Subscript(annotation)) = param.parameter.annotation.as_deref() else {
                continue;
            };
            if typing_name(&annotation.value, &typing) != Some("Annotated")
                || !matches!(annotation.slice.as_ref(),Expr::Tuple(t) if t.elts.len()>=2)
            {
                continue;
            }
            let mut rebound = Rebound {
                counts: &counts,
                found: false,
            };
            rebound.visit_expr(&annotation.slice);
            if rebound.found {
                continue;
            }
            groups
                .entry(dump_expr(source, &annotation.slice))
                .or_insert_with(BTreeMap::new)
                .entry(function.start())
                .or_insert((function.name.as_str(), input.place(annotation.start())));
        }
    }
    groups.into_values().filter(|group|group.len()>=3).map(|group|{
        let count=group.len();
        let (_, (line,column))=*group.first_key_value().unwrap().1;
        let locations:Vec<_>=group.into_values().map(|(name,(line,column))|json!({"function":name,"line":line,"column":column})).collect();
        input.violation(Finding{line,column,end_line:None,end_column:None,
            message:format!("{count} functions repeat the same Annotated parameter contract"),
            expected:json!({"count":count,"locations":locations}),
            hint:"Consider a local alias if the contracts should evolve together and sharing metadata is safe.".to_owned(),fix:None})
    }).collect()
}
