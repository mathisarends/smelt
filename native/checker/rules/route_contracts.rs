//! frameworks/missing-route-contract: FastAPI routes that leave their OpenAPI contract to defaults.
use super::router_names::CONSTRUCTORS as ROUTERS;
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name,
};
use crate::checker::analysis::nodes::assigned_call;
use crate::checker::violation::Violation;
use ruff_python_ast::{Arguments, Decorator, Expr, ModModule, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashSet;

const APPLICATIONS: [&str; 2] = ["fastapi.FastAPI", "fastapi.applications.FastAPI"];
const METHODS: [&str; 9] = [
    "api_route",
    "delete",
    "get",
    "head",
    "options",
    "patch",
    "post",
    "put",
    "trace",
];

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    if !input.parsed.text.text.contains("fastapi") {
        return Vec::new();
    }
    let module = input.parsed.module();
    let routers = documented_routers(input, module);
    if routers.is_empty() {
        return Vec::new();
    }
    module
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .flat_map(|function| {
            function
                .decorator_list
                .iter()
                .filter_map(|decorator| finding(input, function, decorator, &routers))
        })
        .collect()
}

/// The routers and applications of the module body whose routes appear in the OpenAPI schema.
fn documented_routers<'a>(input: &RuleInput<'_>, module: &'a ModModule) -> HashSet<&'a str> {
    let counts = BindingCounts::new(module, Coverage::Direct);
    if counts.get("*") > 0 {
        return HashSet::new();
    }
    let mut imports = direct_import_bindings(module, &input.source.module, input.source.is_package);
    imports.retain(|name, _| counts.get(name) == 1);
    module
        .body
        .iter()
        .filter_map(assigned_call)
        .filter(|(name, call)| {
            counts.get(name) == 1
                && !is_hidden(&call.arguments)
                && qualified_name(&call.func, &imports).is_some_and(|constructor| {
                    ROUTERS.contains(&constructor.as_str())
                        || APPLICATIONS.contains(&constructor.as_str())
                })
        })
        .map(|(name, _)| name)
        .collect()
}

fn finding(
    input: &RuleInput<'_>,
    function: &StmtFunctionDef,
    decorator: &Decorator,
    routers: &HashSet<&str>,
) -> Option<Violation> {
    let arguments = route_arguments(decorator, routers)?;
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

/// The arguments of `@router.get(...)` when `router` is one of `routers`.
fn route_arguments<'a>(decorator: &'a Decorator, routers: &HashSet<&str>) -> Option<&'a Arguments> {
    let Expr::Call(call) = &decorator.expression else {
        return None;
    };
    let Expr::Attribute(method) = call.func.as_ref() else {
        return None;
    };
    let Expr::Name(owner) = method.value.as_ref() else {
        return None;
    };
    (METHODS.contains(&method.attr.as_str()) && routers.contains(owner.id.as_str()))
        .then_some(&call.arguments)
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
    // FastAPI Canon's response= carries the status and the content of the response.
    let has_response = is_set("response");
    let mut missing = Vec::new();
    if !is_set("operation_id") {
        missing.push("operation_id");
    }
    if !has_response && !is_set("status_code") {
        missing.push("status_code");
    }
    // None is a declaration here: FastAPI then documents no response schema.
    if !has_response && arguments.find_keyword("response_model").is_none() {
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
