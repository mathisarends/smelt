//! tests/fixture-shadowing: a module fixture replaces an ancestor fixture of the same name.
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::files::SourceFile;
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt, StmtFunctionDef};
use serde_json::json;
use std::collections::{BTreeMap, HashMap};

type Sources<'a> = [(&'a SourceFile, &'a ParsedSource)];

pub(in crate::checker) fn fixture_shadows<'s>(
    rule: &CatalogRule,
    all_tests: &Sources<'_>,
    tests: &Sources<'_>,
    severity: impl Fn(&str) -> Option<&'s str>,
) -> Vec<Violation> {
    let conftests: HashMap<_, _> = all_tests
        .iter()
        .filter_map(|(file, parsed)| {
            let (directory, filename) = split_path(&file.path);
            (filename == "conftest.py")
                .then(|| (directory, (&file.path, *parsed, fixtures(parsed))))
        })
        .collect();
    let mut found = Vec::new();
    for &(file, parsed) in tests {
        let (directory, filename) = split_path(&file.path);
        if !(filename.starts_with("test_") || filename.ends_with("_test.py")) {
            continue;
        }
        let Some(level) = severity(&file.path) else {
            continue;
        };
        let scopes: Vec<_> = std::iter::successors(Some(directory), |path| {
            (!path.is_empty()).then(|| split_path(path).0)
        })
        .filter_map(|path| conftests.get(path))
        .collect();
        if scopes.is_empty() {
            continue;
        }
        for (name, function) in fixtures(parsed) {
            if function
                .parameters
                .iter_non_variadic_params()
                .any(|item| item.parameter.name.as_str() == name)
            {
                continue;
            }
            let Some((path, conftest, definition)) =
                scopes.iter().find_map(|(path, conftest, entries)| {
                    entries.get(name).map(|item| (*path, *conftest, *item))
                })
            else {
                continue;
            };
            let (line, column) = parsed
                .text
                .position(usize::from(parsed.function_start(function)));
            let original = conftest
                .text
                .position(usize::from(conftest.function_start(definition)))
                .0;
            found.push(Violation {
                code: rule.code.clone(),
                rule: rule.name.clone(),
                category: rule.category.clone(),
                severity: level.to_owned(),
                message: format!("fixture {name} shadows the registered fixture in {path}"),
                path: file.path.clone(),
                line: Some(line),
                column: Some(column + 1),
                end_line: None,
                end_column: None,
                source_module: None,
                target_module: None,
                import_chain: Vec::new(),
                feature: None,
                layer: None,
                edge: None,
                expected: json!({"fixture": name, "conftest": path, "conftest_line": original}),
                hint: Some("Give a distinct fixture variant its own registered name.".to_owned()),
                fix: None,
            });
        }
    }
    found
}

fn fixtures(parsed: &ParsedSource) -> BTreeMap<&str, &StmtFunctionDef> {
    let tree = parsed.module();
    let bindings = unshadowed_bindings(&parsed.text.text, tree, &[]);
    tree.body
        .iter()
        .filter_map(|statement| {
            let Stmt::FunctionDef(function) = statement else {
                return None;
            };
            Some((registered_name(function, &bindings)?, function))
        })
        .collect()
}

fn registered_name<'a>(
    function: &'a StmtFunctionDef,
    bindings: &HashMap<String, String>,
) -> Option<&'a str> {
    for decorator in &function.decorator_list {
        let target = match &decorator.expression {
            Expr::Call(call) => &call.func,
            other => other,
        };
        if !matches!(
            qualified_name(target, bindings).as_deref(),
            Some("pytest.fixture" | "pytest_asyncio.fixture")
        ) {
            continue;
        }
        if let Expr::Call(call) = &decorator.expression
            && let Some(name) = call
                .arguments
                .keywords
                .iter()
                .find(|keyword| keyword.arg.as_ref().is_some_and(|name| name == "name"))
        {
            return match &name.value {
                Expr::StringLiteral(text) => Some(text.value.to_str()),
                _ => None,
            };
        }
        return Some(function.name.as_str());
    }
    None
}

fn split_path(path: &str) -> (&str, &str) {
    path.rsplit_once('/').unwrap_or(("", path))
}
