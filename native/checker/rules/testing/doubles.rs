//! Reviews for dispersed port doubles and unspecced object mocks.
use super::{Report, TestProject, is_production};
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::analysis::namespace::{Namespace, namespace_of, resolve_dotted};
use crate::checker::analysis::workspace::member_for_path;
use crate::checker::files::SourceFile;
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

type Files<'a> = [(&'a SourceFile, &'a ParsedSource)];

pub(in crate::checker) fn duplicate_doubles<'s>(
    rule: &CatalogRule,
    sources: &Files<'_>,
    tests: &Files<'_>,
    members: &[String],
    minimum: usize,
    severity: impl Fn(&str) -> Option<&'s str>,
) -> Vec<Violation> {
    let namespaces: HashMap<_, Namespace> = sources
        .iter()
        .map(|(file, parsed)| {
            (
                file.module.as_str(),
                namespace_of(
                    &parsed.text.text,
                    parsed.module(),
                    &file.module,
                    file.is_package,
                ),
            )
        })
        .collect();
    let ports = ports(sources);
    let mut groups: BTreeMap<_, Vec<_>> = BTreeMap::new();
    for &(file, parsed) in tests {
        let name = file.path.rsplit('/').next().unwrap_or(&file.path);
        if !(name.starts_with("test_") || name.ends_with("_test.py"))
            || severity(&file.path).is_none()
        {
            continue;
        }
        let bindings = unshadowed_bindings(&parsed.text.text, parsed.module(), &[]);
        for class in classes(parsed) {
            let implemented: BTreeSet<_> = class
                .bases()
                .iter()
                .filter_map(|base| {
                    let qualified = base_name(base, &bindings)?;
                    if ports.contains(&qualified) {
                        return Some(qualified);
                    }
                    let (module, name) = resolve_dotted(&qualified, &namespaces)?;
                    let canonical = format!("{module}.{}", name?);
                    ports.contains(&canonical).then_some(canonical)
                })
                .collect();
            for port in implemented {
                let (line, column) = parsed.text.position(usize::from(class.name.start()));
                groups
                    .entry((member_for_path(members, &file.path), port))
                    .or_default()
                    .push((&file.path, line, column + 1, class.name.as_str()));
            }
        }
    }
    let mut found = Vec::new();
    for ((member, port), doubles) in groups {
        let count = doubles
            .iter()
            .map(|(path, ..)| path)
            .collect::<HashSet<_>>()
            .len();
        if count < minimum {
            continue;
        }
        let (path, line, column, _) = doubles[0];
        let locations: Vec<_> = doubles.iter().map(|(path, line, column, class)| {
            json!({"path": path, "line": line, "column": column, "class": class})
        }).collect();
        let edges: Vec<_> = doubles
            .iter()
            .map(|(path, _, _, class)| format!("{member}:{port}:{path}:{class}"))
            .collect();
        found.push(Violation {
            code: rule.code.clone(),
            rule: rule.name.clone(),
            category: rule.category.clone(),
            severity: severity(path).expect("only enabled paths contribute").to_owned(),
            message: format!("{port} has {} test doubles in {count} test modules", doubles.len()),
            path: path.clone(),
            line: Some(line),
            column: Some(column),
            end_line: None,
            end_column: None,
            source_module: None,
            target_module: None,
            import_chain: Vec::new(),
            feature: None,
            layer: None,
            edge: None,
            expected: json!({"port": port, "modules": count, "min_modules": minimum, "doubles": locations, "double_edges": edges}),
            hint: Some("Share a compatible implementation in conftest or a test support module.".to_owned()),
            fix: None,
        });
    }
    found
}

fn classes(parsed: &ParsedSource) -> impl Iterator<Item = &StmtClassDef> {
    parsed
        .module()
        .body
        .iter()
        .filter_map(|statement| match statement {
            Stmt::ClassDef(class) => Some(class),
            _ => None,
        })
}

fn ports(sources: &Files<'_>) -> HashSet<String> {
    let mut found = HashSet::new();
    for &(file, parsed) in sources {
        let bindings = unshadowed_bindings(&parsed.text.text, parsed.module(), &[]);
        for class in classes(parsed) {
            let interface = class.bases().iter().any(|base| {
                matches!(
                    base_name(base, &bindings).as_deref(),
                    Some("abc.ABC" | "typing.Protocol" | "typing_extensions.Protocol")
                )
            }) || class.arguments.as_deref().is_some_and(|arguments| {
                arguments.keywords.iter().any(|keyword| {
                    keyword.arg.as_ref().is_some_and(|arg| arg == "metaclass")
                        && qualified_name(&keyword.value, &bindings).as_deref()
                            == Some("abc.ABCMeta")
                })
            });
            if interface {
                found.insert(format!("{}.{}", file.module, class.name));
            }
        }
    }
    found
}

fn base_name(base: &Expr, bindings: &HashMap<String, String>) -> Option<String> {
    match base {
        Expr::Subscript(node) => qualified_name(&node.value, bindings),
        _ => qualified_name(base, bindings),
    }
}

pub(super) fn missing_mock_specs(
    report: &Report<'_, '_>,
    project: &TestProject<'_>,
) -> Vec<Violation> {
    let module = report.module;
    let mut found = unspecced_mocks(report);
    let mut seen = HashSet::new();
    for double in &module.namespace_doubles {
        let parts: Vec<&str> = double.callee.split('.').collect();
        if !is_production(&parts, project) || !seen.insert(double.node.start()) {
            continue;
        }
        found.push(report.at_place(
            "SimpleNamespace stands in for an object without a spec".to_owned(),
            double.node.start(),
            json!({"constructor": "types.SimpleNamespace", "passed_to": double.callee}),
            "Pass a fake of the collaborator's type, or a mock created with create_autospec or a spec, instead of a SimpleNamespace holding mocks.",
        ));
    }
    found.sort_by_key(|violation| (violation.line, violation.column));
    found
}

/// Unspecced mock constructions that some test or fixture uses as an object.
fn unspecced_mocks(report: &Report<'_, '_>) -> Vec<Violation> {
    let module = report.module;
    module.calls.iter().filter_map(|call| {
        let name = call.qualified.rsplit('.').next()?;
        if !matches!(name, "Mock" | "MagicMock" | "NonCallableMock" | "NonCallableMagicMock" | "AsyncMock")
            || !call.is_mock()
        {
            return None;
        }
        let Expr::Call(node) = call.node else { return None; };
        if node.arguments.args.first().is_some_and(|arg| !matches!(arg, Expr::NoneLiteral(_)))
            || node.arguments.keywords.iter().any(|keyword| {
                keyword.arg.as_ref().is_none_or(|arg| {
                    matches!(arg.as_str(), "spec" | "spec_set" | "wraps")
                        && !matches!(keyword.value, Expr::NoneLiteral(_))
                })
            })
        {
            return None;
        }
        let (line, column) = module.parsed.text.position(usize::from(node.start()));
        let origin = format!("{}:{line}:{column}", module.path);
        module.project_mock_uses.contains(&origin).then(|| report.at_place(
            format!("{name} stands in for an object without a spec"),
            node.start(),
            json!({"constructor": call.qualified}),
            "Give the mock a spec, spec_set or wraps, or use create_autospec when call signatures matter.",
        ))
    }).collect()
}
