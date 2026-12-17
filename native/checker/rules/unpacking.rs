//! idioms/conditional-dict-unpacking: optional dictionary fields hidden behind conditional **.
use super::{Finding, RuleInput};
use crate::checker::analysis::walk::{TreeNode, tree_nodes};
use crate::checker::violation::Violation;
use ruff_python_ast::Expr;
use ruff_text_size::Ranged;
use serde_json::json;

pub fn conditional(input: &RuleInput<'_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for node in tree_nodes(input.parsed.module()) {
        let TreeNode::Expression(Expr::Dict(dict)) = node else {
            continue;
        };
        let mut branches = dict
            .items
            .iter()
            .filter(|item| item.key.is_none() && matches!(item.value, Expr::If(_)));
        let Some(first) = branches.next() else {
            continue;
        };
        let count = 1 + branches.count();
        let (line, column) = input.place(first.value.start());
        found.push(input.violation(Finding {
            message: "Dictionary construction hides optional fields behind conditional ** unpacking".to_owned(),
            line, column, end_line: None, end_column: None,
            expected: json!({"count": count}),
            hint: "Build optional fields with explicit branches or a model serializer. Preserve evaluation order, key precedence and missing values.".to_owned(),
            fix: None,
        }));
    }
    found
}
