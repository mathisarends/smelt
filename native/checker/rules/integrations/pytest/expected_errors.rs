//! Several expected exceptions behind one test name: in consecutive blocks
//! (tests/bundled-exception-cases) or in a literal loop (tests/independent-case-loop).
use crate::checker::analysis::test_syntax::{
    ExceptionCase, TestFunction, bundled_exceptions, exception_case_loops,
};
use crate::checker::rules::testing::Report;
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, StmtFor};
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

/// `rules.tests/independent-case-loop.exception_loops`: loops that expect one exception per case.
pub fn case_loops(report: &Report<'_, '_>, test: &TestFunction<'_>) -> Vec<Violation> {
    let module = report.module;
    exception_case_loops(test)
        .into_iter()
        .map(|found| {
            let hint = if found.standalone {
                "Parametrize the test over the loop's cases and name each with pytest.param(..., id=...). Keep the exception type and match."
            } else {
                "Move the loop into its own test first, so the other statements do not run once per case. Then parametrize it with pytest.param(..., id=...)."
            };
            report.at_line(
                format!("{} expects one exception per case in a literal loop", test.name),
                module.line(found.node.start()),
                json!({
                    "test": test.name,
                    "cases": case_count(found.node),
                    "kind": "exception-loop",
                    "target": found.case.target,
                    "block_line": module.line(found.case.block.start()),
                    "standalone": found.standalone,
                }),
                hint,
            )
        })
        .collect()
}

pub fn case_count(node: &StmtFor) -> usize {
    match node.iter.as_ref() {
        Expr::List(item) => item.elts.len(),
        Expr::Tuple(item) => item.elts.len(),
        _ => 0,
    }
}
