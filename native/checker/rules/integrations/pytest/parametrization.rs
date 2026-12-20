//! Parametrized tests with unnamed rows, a fixed input or conditional expectations.
use crate::checker::analysis::test_syntax::{
    CaseReview, TestFunction, case_findings, conditional_expectations, parameter_branches,
};
use crate::checker::rules::testing::{Report, TestProject};
use crate::checker::violation::Violation;
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::BTreeSet;

pub(in crate::checker::rules) fn review(
    report: &Report<'_, '_>,
    review: CaseReview,
) -> Vec<Violation> {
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

fn expected_values(report: &Report<'_, '_>, test: &TestFunction<'_>) -> Option<Violation> {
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

pub(in crate::checker::rules) fn parameter_dependent_branches(
    report: &Report<'_, '_>,
    project: &TestProject<'_>,
) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        let branches = parameter_branches(test, module, &project.policy.assertion_helpers);
        let Some(first) = branches.iter().find(|branch| branch.guards_outcome) else {
            if project.policy.expected_values
                && let Some(finding) = expected_values(report, test)
            {
                found.push(finding);
            }
            continue;
        };
        let parameters: BTreeSet<&str> = branches
            .iter()
            .filter(|branch| branch.guards_outcome)
            .flat_map(|branch| branch.parameters.iter().copied())
            .collect();
        let listed: Vec<Value> = branches
            .iter()
            .map(|branch| {
                json!({
                    "line": module.line(branch.statement.start()),
                    "kind": if branch.statement.is_match_stmt() { "match" } else { "if" },
                    "parameters": branch.parameters,
                    "guards_outcome": branch.guards_outcome,
                })
            })
            .collect();
        let names: Vec<&str> = parameters.iter().copied().collect();
        found.push(report.at_line(
            format!(
                "{} checks an outcome only in a branch on its parameter {}",
                test.name,
                names.join(", ")
            ),
            module.line(first.statement.start()),
            json!({"test": test.name, "parameters": parameters, "branches": listed}),
            "Split the cases into separate tests, or pass the differing expectation as a parameter.",
        ));
    }
    found
}
