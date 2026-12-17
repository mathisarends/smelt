//! tests/polling-loop, tests/real-time-wait and tests/elapsed-time-assertion: tests that depend on real time.
use super::{Report, frozen_ranges};
use crate::checker::analysis::test_syntax::{elapsed_assertions, real_sleeps};
use crate::checker::analysis::unparse::unparse;
use crate::checker::violation::Violation;
use ruff_python_ast::Stmt;
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashSet;

pub fn polling_loops(report: &Report<'_, '_>) -> Vec<Violation> {
    let source = report.module.parsed.text.text.as_str();
    let mut reported = HashSet::new();
    real_sleeps(report.module)
        .into_iter()
        .filter_map(|sleep| Some((sleep.polling_loop?, sleep)))
        .filter(|(statement, _)| reported.insert(statement.start()))
        .map(|(statement, sleep)| {
            let (kind, condition) = match statement {
                Stmt::While(node) if !node.test.is_literal_expr() => {
                    ("while", Some(unparse(source, &node.test)))
                }
                Stmt::While(_) => ("while", None),
                _ => ("for", None),
            };
            let interval = unparse(source, sleep.duration);
            report.at_place(
                format!(
                    "{} polls with {}({interval}) until a state changes",
                    sleep.function, sleep.operation
                ),
                statement.start(),
                json!({
                    "function": sleep.function,
                    "scope": sleep.scope.label(),
                    "loop": kind,
                    "condition": condition,
                    "operation": sleep.operation,
                    "interval": interval,
                }),
                "Wait for the event itself, such as an asyncio.Event, a future or a queue the code signals.",
            )
        })
        .collect()
}

pub fn real_time_waits(report: &Report<'_, '_>) -> Vec<Violation> {
    let source = report.module.parsed.text.text.as_str();
    real_sleeps(report.module)
        .into_iter()
        .filter(|sleep| sleep.blocks_test && sleep.polling_loop.is_none())
        .map(|sleep| {
            let duration = unparse(source, sleep.duration);
            report.at_place(
                format!(
                    "{} waits in real time with {}({duration})",
                    sleep.function, sleep.operation
                ),
                sleep.node.start(),
                json!({
                    "function": sleep.function,
                    "scope": sleep.scope.label(),
                    "operation": sleep.operation,
                    "duration": duration,
                }),
                "Wait for an event, future or queue the code signals, or inject a clock; a shorter sleep is not a fix.",
            )
        })
        .collect()
}

pub fn elapsed_time_assertions(report: &Report<'_, '_>) -> Vec<Violation> {
    let source = report.module.parsed.text.text.as_str();
    let frozen = frozen_ranges(report.module);
    elapsed_assertions(report.module)
        .into_iter()
        .filter(|item| !frozen.iter().any(|range| range.contains(item.offset)))
        .map(|item| {
            report.at_place(
                format!("{} asserts how long the code took", item.function),
                item.offset,
                json!({
                    "function": item.function,
                    "scope": item.scope.label(),
                    "clock": item.clock,
                    "assertion": unparse(source, item.check),
                }),
                "Assert the events or the number of calls that make the code fast; measure speed in a separate benchmark suite.",
            )
        })
        .collect()
}
