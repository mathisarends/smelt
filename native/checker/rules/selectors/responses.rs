use crate::checker::analysis::bindings::{Coverage, Names, qualified_name};
use crate::checker::analysis::routes::Routes;
use crate::checker::project_rules::pack::Response;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Arguments, Expr, Number, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>, rule: &Response) -> Vec<Violation> {
    let Some(routes) = Routes::resolve(
        input.source,
        input.parsed,
        Coverage::Full,
        |constructor, arguments| {
            rule.constructors.iter().any(|c| c == constructor)
                && !unknown_options(arguments, &rule.keywords.skip_constructor)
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
        .filter_map(|function| finding(input, function, &routes, rule))
        .collect()
}

fn finding(
    input: &RuleInput<'_>,
    function: &StmtFunctionDef,
    routes: &Routes<'_>,
    rule: &Response,
) -> Option<Violation> {
    let [decorator] = function.decorator_list.as_slice() else {
        return None;
    };
    let arguments = routes.arguments(decorator, &rule.methods)?;
    let [before @ .., Stmt::Return(last)] = function.body.as_slice() else {
        return None;
    };
    if !bare_response(last.value.as_deref()?, &routes.imports, rule) {
        return None;
    }
    let contract = contract_hint(arguments, &routes.imports, rule)?;
    let mut earlier = EarlierReturn::default();
    earlier.visit_body(before);
    if earlier.found {
        return None;
    }
    let name = function.name.as_str();
    let (line, column) = input.place(last.start());
    Some(input.violation(Finding {
        message: format!(
            "{} {name} returns a manual empty HTTP {} response",
            rule.handler, rule.status
        ),
        line,
        column,
        end_line: None,
        end_column: None,
        expected: json!({"name": name, "status_code": rule.status}),
        hint: format!("{contract} Annotate {name} with -> None and drop the manual return."),
        fix: None,
    }))
}

fn bare_response(value: &Expr, imports: &Names<'_>, rule: &Response) -> bool {
    let Expr::Call(call) = value else {
        return false;
    };
    let [status] = call.arguments.keywords.as_ref() else {
        return false;
    };
    call.arguments.args.is_empty()
        && status.arg.as_deref() == Some(rule.keywords.status.as_str())
        && is_no_content(&status.value, imports, rule)
        && qualified_name(&call.func, imports).is_some_and(|name| rule.responses.contains(&name))
}

fn contract_hint(arguments: &Arguments, imports: &Names<'_>, rule: &Response) -> Option<String> {
    if unknown_options(arguments, &rule.keywords.skip_decorator)
        || arguments
            .find_keyword(&rule.keywords.model)
            .is_some_and(|model| !model.value.is_none_literal_expr())
    {
        return None;
    }
    let status = arguments.find_keyword(&rule.keywords.status);
    if status.is_some_and(|code| !is_no_content(&code.value, imports, rule)) {
        return None;
    }
    let Some(response) = arguments.find_keyword(&rule.keywords.contract) else {
        return Some(if status.is_some() {
            format!(
                "Replace {} with {}={} on the decorator.",
                rule.keywords.status, rule.keywords.contract, rule.replacement
            )
        } else {
            format!(
                "Declare {}={} on the decorator.",
                rule.keywords.contract, rule.replacement
            )
        });
    };
    let Expr::Call(call) = &response.value else {
        return None;
    };
    if !qualified_name(&call.func, imports).is_some_and(|name| rule.contracts.contains(&name))
        || !call.arguments.args.is_empty()
        || !call
            .arguments
            .keywords
            .iter()
            .all(|keyword| match keyword.arg.as_deref() {
                Some(name) if name == rule.keywords.contract_status => {
                    is_no_content(&keyword.value, imports, rule)
                }
                Some(name) => rule
                    .keywords
                    .contract_metadata
                    .iter()
                    .any(|field| field == name),
                None => false,
            })
    {
        return None;
    }
    Some(format!(
        "Keep the decorator's existing {} contract.",
        rule.replacement
    ))
}

fn unknown_options(arguments: &Arguments, options: &[String]) -> bool {
    arguments.args.iter().any(Expr::is_starred_expr)
        || arguments.keywords.iter().any(|keyword| {
            keyword
                .arg
                .as_deref()
                .is_none_or(|name| options.iter().any(|field| field == name))
        })
}

fn is_no_content(value: &Expr, imports: &Names<'_>, rule: &Response) -> bool {
    if let Expr::NumberLiteral(number) = value {
        return matches!(&number.value, Number::Int(code) if *code == u32::from(rule.status));
    }
    qualified_name(value, imports).is_some_and(|name| rule.constants.contains(&name))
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
