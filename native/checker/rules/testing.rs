//! tests/private-access to tests/nondeterministic-data, tests/echoed-expectation, tests/missing-skip-reason, tests/parameter-dependent-branch and tests/inline-cleanup: test-quality rules over the analyzed test modules.
mod cases;
pub(in crate::checker) mod doubles;
mod exceptions;
pub(in crate::checker) mod fixtures;
mod skips;
mod timing;

use crate::checker::analysis::dump::dump_expr;
use crate::checker::analysis::test_syntax::{
    CaseReview, StubKind, TestModule, WaitPolicy, call_only_async_mocks, echoed_expectations,
    helper_outcome_review, independent_case_loops, inline_cleanups, opaque_assertions,
    parameter_branches, repeated_cleanup, stubbed_subjects, unbounded_waits, vacuous_outcomes,
};
use crate::checker::analysis::unparse::unparse;
use crate::checker::config::TestPolicy;
use crate::checker::patterns::PathPattern;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use regex::Regex;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Alias, Expr, Stmt};
use ruff_text_size::{Ranged, TextRange, TextSize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

pub const TEST_RULES: [&str; 24] = [
    "tests/private-access",
    "tests/forbidden-mock",
    "tests/string-patch-target",
    "tests/excess-patches",
    "tests/missing-outcome-check",
    "tests/vacuous-assertion",
    "tests/opaque-assertion",
    "tests/unbounded-wait",
    "tests/independent-case-loop",
    "tests/bundled-exception-cases",
    "tests/missing-await-assertion",
    "tests/nondeterministic-data",
    "tests/missing-skip-reason",
    "tests/duplicate-test-double",
    "tests/missing-mock-spec",
    "tests/stubbed-subject",
    "tests/fixture-shadowing",
    "tests/missing-case-id",
    "tests/redundant-parametrization",
    "tests/parameter-dependent-branch",
    "tests/inline-cleanup",
    "tests/echoed-expectation",
    "tests/real-time-wait",
    "tests/elapsed-time-assertion",
];

const GENERATORS: [&str; 19] = [
    "uuid.uuid1",
    "uuid.uuid4",
    "os.urandom",
    "secrets.choice",
    "secrets.randbelow",
    "secrets.randbits",
    "secrets.token_bytes",
    "secrets.token_hex",
    "secrets.token_urlsafe",
    "random.random",
    "random.randint",
    "random.randrange",
    "random.choice",
    "random.choices",
    "random.sample",
    "random.shuffle",
    "random.uniform",
    "random.getrandbits",
    "random.randbytes",
];

const CLOCKS: [&str; 6] = [
    "datetime.datetime.now",
    "datetime.datetime.utcnow",
    "datetime.datetime.today",
    "datetime.date.today",
    "time.time",
    "time.time_ns",
];

/// Calls that freeze or travel the clock for the code they decorate or enclose.
const CLOCK_FREEZERS: [&str; 3] = [
    "freezegun.freeze_time",
    "time_machine.travel",
    "pytest.mark.freeze_time",
];

/// The project facts test rules read.
pub struct TestProject<'a> {
    pub policy: &'a TestPolicy,
    pub known: &'a HashSet<&'a str>,
    /// Test modules and the packages holding them that no source module shares.
    pub test_namespaces: &'a HashSet<String>,
    pub forbidden_mocks: &'a [PathPattern],
    pub tracked_skip_reason: Option<Regex>,
    pub mock_ban: Option<&'a CatalogRule>,
}

struct Report<'r, 'a> {
    rule: &'r CatalogRule,
    module: &'r TestModule<'a>,
}

struct TestFinding {
    message: String,
    line: usize,
    column: Option<usize>,
    target_module: Option<String>,
    expected: Value,
    hint: String,
}

impl Report<'_, '_> {
    fn violation(&self, finding: TestFinding) -> Violation {
        Violation {
            code: self.rule.code.clone(),
            rule: self.rule.name.clone(),
            category: self.rule.category.clone(),
            severity: self.rule.default_severity.clone(),
            message: finding.message,
            path: self.module.path.to_owned(),
            line: Some(finding.line),
            column: finding.column,
            end_line: finding.column.map(|_| finding.line),
            end_column: None,
            source_module: None,
            target_module: finding.target_module,
            import_chain: Vec::new(),
            feature: None,
            layer: None,
            edge: None,
            expected: finding.expected,
            hint: Some(finding.hint),
            fix: None,
        }
    }

    fn at_line(&self, message: String, line: usize, expected: Value, hint: &str) -> Violation {
        self.violation(TestFinding {
            message,
            line,
            column: None,
            target_module: None,
            expected,
            hint: hint.to_owned(),
        })
    }

    fn at_place(
        &self,
        message: String,
        offset: TextSize,
        expected: Value,
        hint: &str,
    ) -> Violation {
        let (line, column) = self.module.place(offset);
        self.violation(TestFinding {
            message,
            line,
            column: Some(column),
            target_module: None,
            expected,
            hint: hint.to_owned(),
        })
    }
}

pub fn check(
    rule: &CatalogRule,
    module: &TestModule<'_>,
    project: &TestProject<'_>,
    mock_banned: bool,
) -> Vec<Violation> {
    let report = Report { rule, module };
    match rule.code.as_str() {
        "tests/private-access" => private_access(&report, project),
        "tests/forbidden-mock" => forbidden_mocks(&report, project),
        "tests/string-patch-target" => string_patch_targets(&report),
        "tests/excess-patches" => excess_patches(&report, project),
        "tests/missing-outcome-check" => missing_outcomes(&report, project),
        "tests/vacuous-assertion" => vacuous_assertions(&report, project),
        "tests/opaque-assertion" => opaque_comparisons(&report),
        "tests/echoed-expectation" => echoes(&report, project),
        "tests/unbounded-wait" => unbounded(&report, project),
        "tests/real-time-wait" => timing::real_time_waits(&report),
        "tests/elapsed-time-assertion" => timing::elapsed_time_assertions(&report),
        "tests/independent-case-loop" => case_loops(&report, project.policy.exception_loops),
        "tests/bundled-exception-cases" => exceptions::bundled_cases(&report),
        "tests/missing-await-assertion" => missing_awaits(&report),
        "tests/nondeterministic-data" => nondeterministic(&report),
        "tests/missing-skip-reason" => untracked_skips(&report, project),
        "tests/missing-mock-spec" if !mock_banned => doubles::missing_mock_specs(&report, project),
        "tests/stubbed-subject" => stubbed(&report),
        "tests/missing-case-id" => cases::review(
            &report,
            CaseReview::MissingId {
                max_string_length: project.policy.max_string_length,
            },
        ),
        "tests/redundant-parametrization" => cases::review(&report, CaseReview::Redundant),
        "tests/parameter-dependent-branch" => parameter_dependent_branches(&report, project),
        "tests/inline-cleanup" => match project.policy.repeated_cleanup_min_tests {
            Some(minimum) => repeated_cleanups(&report, minimum),
            None => cleanups(&report),
        },
        _ => Vec::new(),
    }
}

/// Replacements of the production object or class a test then exercises.
fn stubbed(report: &Report<'_, '_>) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        for replacement in stubbed_subjects(test) {
            let target = format!("{}.{}", replacement.class, replacement.chain.join("."));
            let seam = format!("{}.{}", replacement.class, replacement.chain[0]);
            let (message, hint) = match replacement.kind {
                StubKind::Method => (
                    format!("{} replaces {target} on the object it tests", test.name),
                    "Move this behaviour behind a collaborator the constructor takes, pass a fake or a mock with a spec, and assert the observable result.",
                ),
                StubKind::PrivateCollaborator => (
                    format!(
                        "{} stubs the private collaborator {target} of the object it tests",
                        test.name
                    ),
                    "Inject this collaborator through the constructor as a fake or a mock with a spec, and assert the observable result.",
                ),
            };
            let (line, column) = module.place(replacement.node.start());
            found.push(report.violation(TestFinding {
                message,
                line,
                column: Some(column),
                target_module: Some(target.clone()),
                expected: json!({
                    "test": test.name,
                    "kind": replacement.kind.label(),
                    "target": target,
                    "seam": seam,
                    "receiver": replacement.receiver.unwrap_or("class"),
                    "via": replacement.via,
                    "provenance": replacement.provenance,
                }),
                hint: hint.to_owned(),
            }));
        }
    }
    found
}

fn is_private(name: &str) -> bool {
    name.starts_with('_') && !(name.starts_with("__") && name.ends_with("__"))
}

fn aliases(statement: &Stmt) -> &[Alias] {
    match statement {
        Stmt::Import(node) => &node.names,
        Stmt::ImportFrom(node) => &node.names,
        _ => &[],
    }
}

fn private_access(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let module = report.module;
    let mut accesses: Vec<(TextSize, Option<&Stmt>, &str, &str, &str)> = Vec::new();
    for (node, qualified) in &module.imports {
        accesses.push((node.start(), Some(node), qualified, "import", "module"));
    }
    for (node, qualified) in &module.attributes {
        accesses.push((node.start(), None, qualified, "import", "module"));
    }
    for item in &module.instance_attributes {
        accesses.push((
            item.node.start(),
            None,
            &item.qualified,
            item.provenance,
            "instance",
        ));
    }
    for item in &module.patched_attributes {
        accesses.push((
            item.node.start(),
            None,
            &item.qualified,
            item.provenance,
            "patch",
        ));
    }
    let mut seen: HashSet<(usize, usize, String)> = HashSet::new();
    let mut found = Vec::new();
    for (start, statement, qualified, provenance, access) in accesses {
        let parts: Vec<&str> = qualified.split('.').collect();
        if access == "instance" && !parts.last().is_some_and(|name| is_private(name)) {
            // Importing a private class is one decision, not another finding for
            // each public operation on that instance.
            continue;
        }
        if !is_production(&parts, project) {
            continue;
        }
        let Some(private) = parts.iter().position(|name| is_private(name)) else {
            continue;
        };
        let target = if access == "module" {
            parts[..=private].join(".")
        } else {
            qualified.to_owned()
        };
        let location = statement
            .and_then(|node| {
                aliases(node).iter().find(|alias| {
                    let name = alias.name.as_str();
                    qualified == name
                        || qualified
                            .strip_suffix(name)
                            .is_some_and(|rest| rest.ends_with('.'))
                })
            })
            .map_or(start, Ranged::start);
        let (line, column) = module.place(location);
        if !seen.insert((line, column, target.clone())) {
            continue;
        }
        found.push(
            report.violation(TestFinding {
                message: format!("test accesses private production name {target}"),
                line,
                column: Some(column),
                target_module: Some(target.clone()),
                expected: json!({
                    "private_target": target,
                    "access": access,
                    "provenance": provenance,
                }),
                hint: if access == "patch" {
                    "Inject this collaborator through a constructor or parameter and pass a fake, instead of patching a private name."
                } else {
                    "Test the supported public behavior instead of an internal helper or module."
                }
                .to_owned(),
            }),
        );
    }
    found
}

/// Whether the longest module prefix of a name is a discovered source module.
///
/// A workspace member can share its directory name with its package, so a test
/// module's own name may start with a source package.
fn is_production(parts: &[&str], project: &TestProject<'_>) -> bool {
    (1..=parts.len())
        .rev()
        .find_map(|end| {
            let prefix = parts[..end].join(".");
            if project.known.contains(prefix.as_str()) {
                Some(true)
            } else if project.test_namespaces.contains(&prefix) {
                Some(false)
            } else {
                None
            }
        })
        .unwrap_or(false)
}

fn forbidden_mocks(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let module = report.module;
    if !project
        .forbidden_mocks
        .iter()
        .any(|pattern| pattern.matches(module.path))
    {
        return Vec::new();
    }
    module
        .calls
        .iter()
        .filter(|call| call.is_mock())
        .map(|call| {
            report.at_place(
                format!(
                    "mock operation {} is forbidden in this test path",
                    call.qualified
                ),
                call.node.start(),
                json!({
                    "forbidden_mock_paths": project.policy.forbidden_mock_paths,
                    "operation": call.qualified,
                    "family": call.family(),
                    "provenance": call.provenance,
                }),
                "Exercise the domain with real values and an injected fake instead of a mock.",
            )
        })
        .collect()
}

fn string_patch_targets(report: &Report<'_, '_>) -> Vec<Violation> {
    report
        .module
        .calls
        .iter()
        .filter(|call| call.has_string_target())
        .map(|call| {
            report.at_place(
                "patch uses a literal string target".to_owned(),
                call.node.start(),
                json!({
                    "operation": call.qualified,
                    "family": call.family(),
                    "provenance": call.provenance,
                }),
                "Inject the collaborator, or review deliberate object-based boundary patching.",
            )
        })
        .collect()
}

fn excess_patches(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let Some(maximum) = project.policy.max_patches_per_test else {
        return Vec::new();
    };
    let module = report.module;
    let source = module.parsed.text.text.as_str();
    let mut found = Vec::new();
    for test in &module.tests {
        let patches: Vec<_> = test.calls.iter().filter(|call| call.is_patch()).collect();
        if u64::try_from(patches.len()).unwrap_or(u64::MAX) <= maximum {
            continue;
        }
        let mut counts: HashMap<String, usize> = HashMap::new();
        let mut edges = Vec::with_capacity(patches.len());
        for call in &patches {
            let shape = dump_expr(source, call.node);
            let count = counts.entry(shape.clone()).or_insert(0);
            edges.push(format!("{}:{shape}#{count}", test.name));
            *count += 1;
        }
        let listed: Vec<Value> = patches
            .iter()
            .map(|call| {
                json!({
                    "line": module.line(call.node.start()),
                    "operation": call.qualified,
                    "family": call.family(),
                    "provenance": call.provenance,
                })
            })
            .collect();
        found.push(report.at_line(
            format!(
                "{} has {} patch calls; maximum is {maximum}",
                test.name,
                patches.len()
            ),
            module.function_line(test.node),
            json!({
                "test": test.name,
                "patch_edges": edges,
                "max_patches_per_test": maximum,
                "patches": listed,
            }),
            "Exercise a smaller behavior or inject a fake instead of replacing internal collaborators.",
        ));
    }
    found
}

fn missing_outcomes(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let module = report.module;
    let helpers = &project.policy.assertion_helpers;
    let mut found = Vec::new();
    for test in &module.tests {
        if test.has_assertion(module, helpers) {
            continue;
        }
        let children: Vec<Value> = test
            .calls
            .iter()
            .filter(|call| call.qualified.starts_with("subprocess."))
            .map(|call| {
                json!({
                    "line": module.line(call.node.start()),
                    "operation": call.qualified,
                    "child_assertions": "not inferred",
                })
            })
            .collect();
        let mut hint = "Check an observable result, state, expected exception/warning, or a configured assertion helper. Only one directly executed, eligible same-file helper is followed; imported bodies and further helper calls are not analyzed. helper_review explains missing evidence where known.".to_owned();
        if !children.is_empty() {
            hint.push_str(" Child assertions were not inferred: only checked sys.executable -c calls with statically known script text and direct assertions are recognized. Assert the parent-visible outcome for dynamic scripts or files.");
        }
        found.push(report.at_line(
            format!("{} has no recognized outcome assertion", test.name),
            module.function_line(test.node),
            json!({
                "test": test.name,
                "subprocess_review": children,
                "assertion_helpers": helpers,
                "helper_review": helper_outcome_review(test, module, helpers),
                "analysis_limits": {
                    "helper_hops": 1,
                    "same_file_only": true,
                    "imported_bodies": "not analyzed",
                },
            }),
            &hint,
        ));
    }
    found
}

fn opaque_comparisons(report: &Report<'_, '_>) -> Vec<Violation> {
    let mut found = Vec::new();
    for test in &report.module.tests {
        for (offset, kind) in opaque_assertions(test) {
            found.push(report.at_place(
                format!("{} checks membership with any(), which hides the compared values on failure", test.name),
                offset,
                json!({"test": test.name, "kind": kind}),
                "For a small collection, compare with in or not in on a list of safe fields. Keep short-circuiting where needed and add a diagnostic message.",
            ));
        }
    }
    found
}

fn vacuous_assertions(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        let risks = vacuous_outcomes(test, module, &project.policy.assertion_helpers);
        if risks.is_empty() {
            continue;
        }
        let evidence: Vec<Value> = risks
            .iter()
            .map(|risk| json!({"line": module.line(risk.start()), "kind": risk.kind()}))
            .collect();
        let conditional = risks
            .iter()
            .any(|risk| matches!(risk.kind(), "if" | "match"));
        let (message, hint) = if conditional {
            (
                format!(
                    "{} has no independent outcome check outside conditional or possibly empty paths",
                    test.name
                ),
                "Assert the expected condition or match outcome, or check every case explicitly.",
            )
        } else {
            (
                format!(
                    "{} only checks possibly empty data; its assertions can pass or be skipped without checking an item",
                    test.name
                ),
                "Compare complete output or verify expected presence before iterating; review deliberate empty-result properties.",
            )
        };
        found.push(report.at_line(
            message,
            module.function_line(test.node),
            json!({"test": test.name, "evidence": evidence}),
            hint,
        ));
    }
    found
}

fn echoes(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let module = report.module;
    let source = module.parsed.text.text.as_str();
    let mut found = Vec::new();
    for test in &module.tests {
        let Some(review) = echoed_expectations(test, module, &project.policy.assertion_helpers)
        else {
            continue;
        };
        let echoes: Vec<Value> = review
            .echoes
            .iter()
            .map(|echo| {
                json!({
                    "line": module.line(echo.offset),
                    "kind": echo.kind.label(),
                    "value": unparse(source, echo.value),
                })
            })
            .collect();
        found.push(report.at_line(
            format!("{} only checks values it configured itself", test.name),
            module.function_line(test.node),
            json!({
                "test": test.name,
                "kind": review.echoes[0].kind.label(),
                "echoes": echoes,
                "interaction_assertions": review.interactions,
            }),
            "Delete the test, or assert behaviour that transforms its input.",
        ));
    }
    found
}

fn unbounded(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let module = report.module;
    let policy = WaitPolicy {
        timeout_helpers: &project.policy.timeout_helpers,
        polling_loops: project.policy.polling_loops,
    };
    let mut found = Vec::new();
    for test in &module.tests {
        for wait in unbounded_waits(test, module, policy) {
            let (line, column) = module.place(wait.start());
            let mut expected = json!({
                "test": test.name,
                "kind": "unbounded-wait",
                "operation": wait.qualified,
                "provenance": wait.provenance,
            });
            let (message, hint) = if wait.polling.is_some() {
                let (line, column) = module.place(wait.node.start());
                expected["kind"] = json!("polling-loop");
                expected["yield_location"] = json!({"line": line, "column": column});
                (
                    format!(
                        "{} yields while waiting for a state change without a visible local deadline",
                        test.name
                    ),
                    "Await a completion signal or bound the loop, within a deadline chosen for this test.",
                )
            } else {
                (
                    format!(
                        "{} has no recognized deadline for {}",
                        test.name, wait.qualified
                    ),
                    "Bound this operation locally or review the independently enforced test deadline.",
                )
            };
            if let Some(helper) = &wait.helper {
                expected["operation_location"] = json!({"line": line, "column": column});
                expected["helper"] = json!({
                    "name": helper,
                    "call_line": wait.helper_call_line,
                    "definition_line": wait.helper_line,
                    "call_lines": wait.helper_call_lines,
                });
            }
            found.push(report.at_line(message, line, expected, hint));
        }
        for node in &test.clock_replacements {
            found.push(report.at_line(
                format!("{} replaces the asyncio scheduler/deadline clock", test.name),
                module.line(node.start()),
                json!({
                    "test": test.name,
                    "kind": "scheduler-clock",
                    "operation": "asyncio.AbstractEventLoop.time",
                }),
                "Review an independent real-time guard; deadlines using this clock can also freeze.",
            ));
        }
    }
    found
}

fn case_loops(report: &Report<'_, '_>, exception_loops: bool) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        for candidate in independent_case_loops(test) {
            let cases = exceptions::case_count(candidate);
            found.push(report.at_line(
                format!(
                    "{} repeats candidate independent cases in a literal loop",
                    test.name
                ),
                module.line(candidate.start()),
                json!({"test": test.name, "cases": cases}),
                "Review parametrization with descriptive IDs; preserve stateful lifecycles.",
            ));
        }
        if exception_loops {
            found.extend(exceptions::case_loops(report, test));
        }
    }
    found
}

fn parameter_dependent_branches(
    report: &Report<'_, '_>,
    project: &TestProject<'_>,
) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        let branches = parameter_branches(test, module, &project.policy.assertion_helpers);
        let Some(first) = branches.iter().find(|branch| branch.guards_outcome) else {
            if project.policy.expected_values
                && let Some(finding) = cases::expected_values(report, test)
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

fn repeated_cleanups(report: &Report<'_, '_>, minimum: usize) -> Vec<Violation> {
    let module = report.module;
    let repeated = repeated_cleanup(&module.tests, minimum);
    let Some(first) = repeated.first() else {
        return Vec::new();
    };
    let anchor = first.tests[0];
    let groups: Vec<_> = repeated.iter().map(|group| {
        let locations: Vec<_> = group.tests.iter().map(|test| json!({
            "test": test.name, "line": module.function_line(test.node),
        })).collect();
        json!({
            "factory": group.lifecycle.factory, "method": group.lifecycle.method,
            "await_factory": group.lifecycle.await_factory, "await_cleanup": group.lifecycle.await_cleanup,
            "locations": locations,
        })
    }).collect();
    let message = format!(
        "{} tests release {}() with {}() in their own finally blocks",
        first.tests.len(),
        first.lifecycle.factory,
        first.lifecycle.method
    );
    vec![report.at_line(
        message, module.function_line(anchor.node),
        json!({"test":anchor.name, "min_tests": minimum, "groups": groups}),
        "Share setup and release in a yield fixture or context manager if the tests need the same lifecycle.",
    )]
}

fn cleanups(report: &Report<'_, '_>) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        let blocks = inline_cleanups(test);
        let Some(first) = blocks.first() else {
            continue;
        };
        let listed: Vec<Value> = blocks
            .iter()
            .map(|block| {
                json!({
                    "line": module.line(block.start()),
                    "cleanup_line": module.line(block.finalbody[0].start()),
                    "statements": block.finalbody.len(),
                })
            })
            .collect();
        found.push(report.at_line(
            format!("{} cleans up in its own finally block", test.name),
            module.line(first.start()),
            json!({"test": test.name, "cleanups": listed}),
            "Move the setup and this cleanup into a yield fixture or a context manager.",
        ));
    }
    found
}

fn missing_awaits(report: &Report<'_, '_>) -> Vec<Violation> {
    let module = report.module;
    let mut found = Vec::new();
    for test in &module.tests {
        for observation in call_only_async_mocks(test, module.parsed) {
            found.push(report.at_line(
                format!(
                    "{} checks calls to {} without await evidence",
                    test.name, observation.receiver
                ),
                module.line(observation.node.start()),
                json!({
                    "test": test.name,
                    "receiver": observation.receiver,
                    "async_callable": observation.async_callable,
                    "provenance": observation.provenance,
                }),
                "Check this operation was awaited when execution matters; review deliberate awaitable creation/scheduling.",
            ));
        }
    }
    found
}

fn nondeterministic(report: &Report<'_, '_>) -> Vec<Violation> {
    let module = report.module;
    let frozen = frozen_ranges(module);
    let mut calls: BTreeMap<usize, BTreeSet<&str>> = BTreeMap::new();
    for call in &module.calls {
        let qualified = call.qualified.as_str();
        let clock = CLOCKS.contains(&qualified);
        if !(clock || GENERATORS.contains(&qualified)) {
            continue;
        }
        if clock
            && frozen
                .iter()
                .any(|range| range.contains_range(call.node.range()))
        {
            continue;
        }
        calls
            .entry(module.line(call.node.start()))
            .or_default()
            .insert(qualified);
    }
    calls
        .into_iter()
        .map(|(line, generators)| {
            let clocks = generators
                .iter()
                .filter(|name| CLOCKS.contains(name))
                .count();
            let (message, hint) = if clocks == generators.len() {
                (
                    "review wall-clock test data; prefer a fixed instant or an injected clock",
                    "Pass a fixed instant such as datetime(2026, 1, 1, tzinfo=UTC) or an injected clock or now parameter; a freeze_time or time_machine.travel context also counts. Keep tests of clock adapters with a specific reason.",
                )
            } else if clocks == 0 {
                (
                    "review random test data; prefer fixed inputs or a seeded local generator",
                    "Use fixed IDs/values for incidental setup; keep intentional randomness tests with a specific reason.",
                )
            } else {
                (
                    "review random and wall-clock test data; prefer fixed inputs and a fixed instant",
                    "Use fixed IDs/values and a fixed instant or injected clock for incidental setup; keep intentional randomness and clock tests with a specific reason.",
                )
            };
            report.at_line(
                message.to_owned(),
                line,
                json!({"generators": generators, "automatic_rewrite": false}),
                hint,
            )
        })
        .collect()
}

fn untracked_skips(report: &Report<'_, '_>, project: &TestProject<'_>) -> Vec<Violation> {
    let pattern = &project.policy.skip_reason_pattern;
    let Some(tracked) = &project.tracked_skip_reason else {
        return Vec::new();
    };
    skips::untracked_skips(report.module, tracked)
        .into_iter()
        .map(|skip| {
            let action = match skip.kind {
                skips::Kind::Skip => "skips a test",
                skips::Kind::Xfail => "expects a test to fail",
                skips::Kind::Rerun => "reruns a failing test",
            };
            let (message, hint) = if skip.environment {
                (
                    format!("{} {action} without a reason", skip.form),
                    "Name the environment limit, for example reason=\"needs POSIX signals\", so the condition can be reviewed.".to_owned(),
                )
            } else {
                (
                    format!("{} {action} without a tracked reason", skip.form),
                    format!(
                        "Fix the test, or add reason=\"#123: <why>\" (matching rules.tests/missing-skip-reason.reason_pattern `{pattern}`) so it can be found and removed later."
                    ),
                )
            };
            report.at_place(
                message,
                skip.offset,
                json!({
                    "form": skip.form,
                    "kind": skip.kind.label(),
                    "reason": skip.reason,
                    "environment_condition": skip.environment,
                    "skip_reason_pattern": pattern,
                }),
                &hint,
            )
        })
        .collect()
}

/// The code a freeze_time or time_machine context or decorator runs on a fixed clock.
///
/// Tests that request pytest-freezer's `freezer` fixture run frozen as a whole.
fn frozen_ranges(module: &TestModule<'_>) -> Vec<TextRange> {
    let freezers: HashSet<TextRange> = module
        .calls
        .iter()
        .filter(|call| CLOCK_FREEZERS.contains(&call.qualified.as_str()))
        .map(|call| call.node.range())
        .collect();
    let mut collector = FrozenCode {
        freezers: &freezers,
        found: Vec::new(),
    };
    if !freezers.is_empty() {
        collector.visit_body(&module.parsed.module().body);
    }
    for test in &module.tests {
        let parameters = &test.node.parameters;
        if parameters
            .iter_non_variadic_params()
            .any(|parameter| parameter.parameter.name.as_str() == "freezer")
        {
            collector.found.push(test.node.range());
        }
    }
    collector.found
}

struct FrozenCode<'f> {
    freezers: &'f HashSet<TextRange>,
    found: Vec<TextRange>,
}

impl FrozenCode<'_> {
    fn freezes(&self, expression: &Expr) -> bool {
        self.freezers.contains(&expression.range())
    }
}

impl<'a> Visitor<'a> for FrozenCode<'_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::With(node)
                if node
                    .items
                    .iter()
                    .any(|item| self.freezes(&item.context_expr)) =>
            {
                if let (Some(first), Some(last)) = (node.body.first(), node.body.last()) {
                    self.found.push(TextRange::new(first.start(), last.end()));
                }
            }
            Stmt::FunctionDef(node)
                if node
                    .decorator_list
                    .iter()
                    .any(|decorator| self.freezes(&decorator.expression)) =>
            {
                self.found.push(node.range());
            }
            Stmt::ClassDef(node)
                if node
                    .decorator_list
                    .iter()
                    .any(|decorator| self.freezes(&decorator.expression)) =>
            {
                self.found.push(node.range());
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}
