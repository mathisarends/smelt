//! fastapi/missing-route-contract: FastAPI routes that leave their OpenAPI contract to defaults.
use crate::checker::analysis::bindings::Coverage;
use crate::checker::analysis::fastapi_routes::{FASTAPI_ROUTERS, Routes};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::{Arguments, Decorator, Expr, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;

const APPLICATIONS: [&str; 2] = ["fastapi.FastAPI", "fastapi.applications.FastAPI"];

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    if !input.parsed.text.text.contains("fastapi") {
        return Vec::new();
    }
    let Some(routes) = Routes::resolve(
        input.source,
        input.parsed,
        Coverage::Direct,
        |constructor, arguments| {
            (FASTAPI_ROUTERS.contains(&constructor) || APPLICATIONS.contains(&constructor))
                && !is_hidden(arguments)
        },
    ) else {
        return Vec::new();
    };
    input
        .parsed
        .module()
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .flat_map(|function| {
            function
                .decorator_list
                .iter()
                .filter_map(|decorator| finding(input, function, decorator, &routes))
        })
        .collect()
}

fn finding(
    input: &RuleInput<'_>,
    function: &StmtFunctionDef,
    decorator: &Decorator,
    routes: &Routes<'_>,
) -> Option<Violation> {
    let arguments = routes.arguments(decorator)?;
    // A ** argument can carry any of the declarations.
    if is_hidden(arguments) || arguments.keywords.iter().any(|it| it.arg.is_none()) {
        return None;
    }
    let missing = missing_declarations(arguments);
    if missing.is_empty() {
        return None;
    }
    let name = function.name.as_str();
    let (line, column) = input.place(decorator.start());
    Some(input.violation(Finding {
        message: format!("route {name} does not declare {}", listed(&missing)),
        line,
        column,
        end_line: None,
        end_column: None,
        expected: json!({"name": name, "missing": missing}),
        hint: hint(&missing),
        fix: None,
    }))
}

/// Whether `include_in_schema` is set to anything but `True`.
fn is_hidden(arguments: &Arguments) -> bool {
    arguments.find_keyword("include_in_schema").is_some_and(
        |keyword| !matches!(&keyword.value, Expr::BooleanLiteral(literal) if literal.value),
    )
}

fn missing_declarations(arguments: &Arguments) -> Vec<&'static str> {
    let is_set = |name: &str| {
        arguments
            .find_keyword(name)
            .is_some_and(|keyword| !keyword.value.is_none_literal_expr())
    };
    let mut missing = Vec::new();
    if !is_set("operation_id") {
        missing.push("operation_id");
    }
    if !is_set("status_code") {
        missing.push("status_code");
    }
    // None is a declaration here: FastAPI then documents no response schema.
    if arguments.find_keyword("response_model").is_none() {
        missing.push("response_model");
    }
    missing
}

fn hint(missing: &[&str]) -> String {
    let declarations: Vec<&str> = missing
        .iter()
        .map(|name| match *name {
            "operation_id" => "operation_id with a stable name that is unique in the API",
            "status_code" => "status_code with the success status, which is 200 by default",
            _ => "response_model with the returned schema, or None without a response schema",
        })
        .collect();
    format!("Declare on the decorator: {}.", declarations.join("; "))
}

fn listed(names: &[&str]) -> String {
    match names {
        [first, middle, last] => format!("{first}, {middle} or {last}"),
        _ => names.join(" or "),
    }
}
