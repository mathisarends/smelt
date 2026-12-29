use crate::checker::analysis::bindings::Coverage;
use crate::checker::analysis::routes::Routes;
use crate::checker::project_rules::pack::Keyword;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::{Arguments, Decorator, Expr, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(
    input: &RuleInput<'_>,
    constructors: &[String],
    methods: &[String],
    enabled_by: &str,
    required: &[Keyword],
) -> Vec<Violation> {
    let Some(routes) = Routes::resolve(
        input.source,
        input.parsed,
        Coverage::Direct,
        |constructor, arguments| {
            constructors.iter().any(|c| c == constructor) && !is_hidden(arguments, enabled_by)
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
            function.decorator_list.iter().filter_map(|decorator| {
                finding(
                    input, function, decorator, &routes, methods, enabled_by, required,
                )
            })
        })
        .collect()
}

fn finding(
    input: &RuleInput<'_>,
    function: &StmtFunctionDef,
    decorator: &Decorator,
    routes: &Routes<'_>,
    methods: &[String],
    enabled_by: &str,
    required: &[Keyword],
) -> Option<Violation> {
    let arguments = routes.arguments(decorator, methods)?;
    // A ** argument can carry any of the declarations.
    if is_hidden(arguments, enabled_by) || arguments.keywords.iter().any(|it| it.arg.is_none()) {
        return None;
    }
    let missing: Vec<_> = required
        .iter()
        .filter(|key| {
            arguments
                .find_keyword(&key.name)
                .is_none_or(|kw| !key.allow_none && kw.value.is_none_literal_expr())
        })
        .map(|key| key.name.as_str())
        .collect();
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
        hint: format!(
                "Declare on the decorator: {}.",
                required
                    .iter()
                    .filter(|key| missing.contains(&key.name.as_str()))
                    .map(|key| format!("{} {}", key.name, key.hint))
                    .collect::<Vec<_>>()
                    .join("; ")
            ),
        fix: None,
    }))
}

fn is_hidden(arguments: &Arguments, enabled_by: &str) -> bool {
    arguments.find_keyword(enabled_by).is_some_and(
        |keyword| !matches!(&keyword.value, Expr::BooleanLiteral(literal) if literal.value),
    )
}

fn listed(names: &[&str]) -> String {
    match names {
        [first, middle, last] => format!("{first}, {middle} or {last}"),
        _ => names.join(" or "),
    }
}
