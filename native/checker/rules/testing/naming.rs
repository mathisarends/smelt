//! tests/name-convention: test names a project's own patterns forbid.
use super::Report;
use crate::checker::violation::Violation;
use regex::Regex;
use serde_json::json;

/// One finding per definition, for the first pattern that matches from the start of the name.
pub fn forbidden_names(report: &Report<'_, '_>, patterns: &[Regex]) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        let name = test.node.name.as_str();
        let forbids = |pattern: &&Regex| pattern.find(name).is_some_and(|hit| hit.start() == 0);
        let Some(pattern) = patterns.iter().find(forbids) else {
            continue;
        };
        // pytest does not collect a fixture, whatever its name.
        if module
            .fixtures
            .iter()
            .any(|fixture| std::ptr::eq(fixture.node, test.node))
        {
            continue;
        }
        found.push(report.at_line(
            format!("{} matches the forbidden name pattern {pattern}", test.name),
            module.function_line(test.node),
            json!({"test": test.name, "name": name, "pattern": pattern.as_str()}),
            "Read the assertions and name the observable outcome and relevant condition. Preserve external references to the pytest node ID.",
        ));
    }
    found
}
