//! Parametrized tests with unnamed rows, a fixed input or conditional expectations.
use super::Report;
use crate::checker::analysis::test_syntax::{
    CaseReview, TestFunction, case_findings, conditional_expectations,
};
use crate::checker::violation::Violation;
use serde_json::json;
use std::collections::BTreeSet;

pub(super) fn review(report: &Report<'_, '_>, review: CaseReview) -> Vec<Violation> {
    let module = report.module;
    if module.custom_ids {
        return Vec::new();
    }
    let mut found = Vec::new();
    for test in &module.tests {
        for finding in case_findings(test, &review) {
            let count = finding.rows.len();
            let names = finding.parameters.join(", ");
            let (message, hint) = match review {
                CaseReview::MissingId { .. } => (
                    format!(
                        "{} has {count} cases for {names} without explicit IDs",
                        test.name
                    ),
                    "Name the difference between these cases with pytest.param(..., id=...).",
                ),
                CaseReview::Redundant => (
                    format!("{} parametrizes {names} with one fixed value", test.name),
                    "Move the fixed value into the test and remove its parameter.",
                ),
            };
            let rows: Vec<_> = finding
                .rows
                .iter()
                .map(|offset| {
                    let (line, column) = module.place(*offset);
                    json!({"line": line, "column": column})
                })
                .collect();
            found.push(report.at_place(
                message,
                finding.decorator,
                json!({
                    "test": test.name,
                    "parameters": finding.parameters,
                    "cases": finding.cases,
                    "affected": count,
                    "rows": rows,
                }),
                hint,
            ));
        }
    }
    found
}

pub(super) fn expected_values(
    report: &Report<'_, '_>,
    test: &TestFunction<'_>,
) -> Option<Violation> {
    let module = report.module;
    let choices = conditional_expectations(test, &module.parsed.text.text);
    let first = choices.first()?;
    let parameters: BTreeSet<_> = choices
        .iter()
        .flat_map(|item| item.parameters.iter().copied())
        .collect();
    let expressions: Vec<_> = choices
        .iter()
        .map(|choice| {
            let (line, column) = module.place(choice.offset);
            json!({"line": line, "column": column, "parameters": choice.parameters})
        })
        .collect();
    let names = parameters.into_iter().collect::<Vec<_>>();
    Some(report.at_place(
        format!("{} selects an expected value based on {}", test.name, names.join(", ")),
        first.offset,
        json!({"test": test.name, "parameters": names, "kind": "expected_value", "expressions": expressions}),
        "Pass the expected value beside its input and compare against that parameter.",
    ))
}
