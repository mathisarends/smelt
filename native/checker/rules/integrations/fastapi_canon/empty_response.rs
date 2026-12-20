//! fastapi-canon/prefer-empty-response: let the route declare a bodyless HTTP 204.
use crate::checker::analysis::bindings::{Coverage, Names, qualified_name};
use crate::checker::analysis::fastapi_routes::{CANON_ROUTERS, Routes};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Arguments, Expr, Number, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    if !input.parsed.text.text.contains("fastapi_canon") {
        return Vec::new();
    }
    let Some(routes) = Routes::resolve(
        input.source,
        input.parsed,
        Coverage::Full,
        |constructor, arguments| {
            CANON_ROUTERS.contains(&constructor)
                && !unknown_options(
                    arguments,
                    &["responses", "default_response_class", "route_class"],
                )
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
        .filter_map(|function| finding(input, function, &routes))
        .collect()
}

fn finding(
    input: &RuleInput<'_>,
    function: &StmtFunctionDef,
    routes: &Routes<'_>,
) -> Option<Violation> {
    let [decorator] = function.decorator_list.as_slice() else {
        return None;
    };
    let arguments = routes.arguments(decorator)?;
    let [before @ .., Stmt::Return(last)] = function.body.as_slice() else {
        return None;
    };
    if !bare_response(last.value.as_deref()?, &routes.imports) {
        return None;
    }
    let contract = contract_hint(arguments, &routes.imports)?;
    let mut earlier = EarlierReturn::default();
    earlier.visit_body(before);
    if earlier.found {
        return None;
    }
    let name = function.name.as_str();
    let (line, column) = input.place(last.start());
    Some(input.violation(Finding {
        message: format!("FastAPI Canon handler {name} returns a manual empty HTTP 204 response"),
        line,
        column,
        end_line: None,
        end_column: None,
        expected: json!({"name": name, "status_code": 204}),
        hint: format!("{contract} Annotate {name} with -> None and drop the manual return."),
        fix: None,
    }))
}

fn bare_response(value: &Expr, imports: &Names<'_>) -> bool {
    let Expr::Call(call) = value else {
        return false;
    };
    let [status] = call.arguments.keywords.as_ref() else {
        return false;
    };
    call.arguments.args.is_empty()
        && status.arg.as_deref() == Some("status_code")
        && is_no_content(&status.value, imports)
        && matches!(
            qualified_name(&call.func, imports).as_deref(),
            Some(
                "fastapi.Response" | "fastapi.responses.Response" | "starlette.responses.Response"
            )
        )
}

fn contract_hint(arguments: &Arguments, imports: &Names<'_>) -> Option<&'static str> {
    if unknown_options(arguments, &["responses", "response_class", "openapi_extra"])
        || arguments
            .find_keyword("response_model")
            .is_some_and(|model| !model.value.is_none_literal_expr())
    {
        return None;
    }
    let status = arguments.find_keyword("status_code");
    if status.is_some_and(|code| !is_no_content(&code.value, imports)) {
        return None;
    }
    let Some(response) = arguments.find_keyword("response") else {
        return Some(if status.is_some() {
            "Replace status_code with response=CanonResponse.empty() on the decorator."
        } else {
            "Declare response=CanonResponse.empty() on the decorator."
        });
    };
    let Expr::Call(call) = &response.value else {
        return None;
    };
    if !matches!(
        qualified_name(&call.func, imports).as_deref(),
        Some("fastapi_canon.CanonResponse.empty" | "fastapi_canon.response.CanonResponse.empty")
    ) || !call.arguments.args.is_empty()
        || !call
            .arguments
            .keywords
            .iter()
            .all(|keyword| match keyword.arg.as_deref() {
                Some("status") => is_no_content(&keyword.value, imports),
                Some("description") => true,
                _ => false,
            })
    {
        return None;
    }
    Some("Keep the decorator's existing CanonResponse.empty() contract.")
}

fn unknown_options(arguments: &Arguments, options: &[&str]) -> bool {
    arguments.args.iter().any(Expr::is_starred_expr)
        || arguments.keywords.iter().any(|keyword| {
            keyword
                .arg
                .as_deref()
                .is_none_or(|name| options.contains(&name))
        })
}

fn is_no_content(value: &Expr, imports: &Names<'_>) -> bool {
    if let Expr::NumberLiteral(number) = value {
        return matches!(&number.value, Number::Int(code) if *code == 204);
    }
    matches!(
        qualified_name(value, imports).as_deref(),
        Some("fastapi.status.HTTP_204_NO_CONTENT" | "starlette.status.HTTP_204_NO_CONTENT")
    )
}

#[derive(Default)]
struct EarlierReturn {
    found: bool,
}

impl<'a> Visitor<'a> for EarlierReturn {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::ClassDef(_) | Stmt::FunctionDef(_) => {}
            Stmt::Return(_) => self.found = true,
            _ => visitor::walk_stmt(self, statement),
        }
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}
