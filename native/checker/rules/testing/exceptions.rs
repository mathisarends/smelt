//! tests/bundled-exception-cases: several expected exceptions behind one test name.
use super::Report;
use crate::checker::analysis::test_syntax::{ExceptionCase, bundled_exceptions};
use crate::checker::violation::Violation;
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::BTreeSet;

pub fn bundled_cases(report: &Report<'_, '_>) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        let cases: Vec<ExceptionCase<'_>> = bundled_exceptions(test);
        if cases.is_empty() {
            continue;
        }
        let targets: BTreeSet<&str> = cases.iter().map(|case| case.target.as_str()).collect();
        let blocks: Vec<Value> = cases
            .iter()
            .map(|case| json!({"line": module.line(case.block.start()), "target": case.target}))
            .collect();
        let hint = if targets.len() == 1 {
            "Parametrize the input and name each case with pytest.param(..., id=...). Keep every exception type and match. Keep the sequence if a later call depends on an earlier one."
        } else {
            "Write one test per operation and parametrize the cases that share one. Keep every exception type and match. Keep the sequence if a later call depends on an earlier one."
        };
        found.push(report.at_line(
            format!(
                "{} expects {} separate exceptions in one test",
                test.name,
                cases.len()
            ),
            module.function_line(test.node),
            json!({
                "test": test.name,
                "cases": cases.len(),
                "targets": targets,
                "blocks": blocks,
            }),
            hint,
        ));
    }
    found
}
