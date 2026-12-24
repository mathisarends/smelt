//! fastapi/redundant-router-name: a module's only FastAPI router has a name other than `router`.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name,
};
use crate::checker::analysis::fastapi_routes::{CANON_ROUTERS, FASTAPI_ROUTERS};
use crate::checker::analysis::nodes::assigned_call;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::{Decorator, Expr, ModModule, Stmt};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;

const NAME: &str = "router";

pub(in crate::checker::rules) struct Binding<'a> {
    pub name: &'a str,
    pub start: TextSize,
    pub suggested: String,
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    candidate(input).into_iter().collect()
}

fn candidate(input: &RuleInput<'_>) -> Option<Violation> {
    if !input.parsed.text.text.contains("fastapi") {
        return None;
    }
    let module = input.parsed.module();
    let counts = BindingCounts::new(module, Coverage::Direct);
    let Binding {
        name,
        start,
        suggested,
    } = unique_binding(input, module, &counts, NAME, |constructor| {
        FASTAPI_ROUTERS.contains(&constructor) || CANON_ROUTERS.contains(&constructor)
    })?;
    if !declares_endpoints(module, name) {
        return None;
    }
    let (line, column) = input.place(start);
    Some(input.violation(Finding {
        message: format!("the module's only router is named {name} instead of {suggested}"),
        line,
        column,
        end_line: None,
        end_column: None,
        expected: json!({
            "name": name,
            "suggested_name": suggested,
            "automatic_rename": false,
        }),
        hint: hint(&input.source.module, name, &suggested),
        fix: None,
    }))
}

/// A single module-level instance whose shorter name is free.
pub(in crate::checker::rules) fn unique_binding<'a>(
    input: &RuleInput<'_>,
    module: &'a ModModule,
    counts: &BindingCounts<'_>,
    role: &str,
    matches: impl Fn(&str) -> bool,
) -> Option<Binding<'a>> {
    if counts.get("*") > 0 {
        return None;
    }
    let mut imports = direct_import_bindings(module, &input.source.module, input.source.is_package);
    imports.retain(|name, _| counts.get(name) == 1);
    let mut instances = module.body.iter().filter_map(|statement| {
        let (name, call) = assigned_call(statement)?;
        let constructor = qualified_name(&call.func, &imports)?;
        matches(&constructor).then(|| (name, statement.start()))
    });
    let (name, start) = instances.next()?;
    let bare = name.trim_start_matches('_');
    let suggested = format!("{}{role}", &name[..name.len() - bare.len()]);
    (instances.next().is_none()
        && bare != role
        && counts.get(name) == 1
        && counts.get(&suggested) == 0)
        .then_some(Binding {
            name,
            start,
            suggested,
        })
}

/// Whether `name` decorates a function or class of the module body, as in `@name.get("/")`.
///
/// A router that only wraps other routers declares none. It often sits next to an import of
/// the router it wraps, which already uses the plain name.
fn declares_endpoints(module: &ModModule, name: &str) -> bool {
    module.body.iter().any(|statement| {
        let decorators = match statement {
            Stmt::FunctionDef(node) => &node.decorator_list,
            Stmt::ClassDef(node) => &node.decorator_list,
            _ => return false,
        };
        decorators
            .iter()
            .any(|decorator| registers_on(decorator, name))
    })
}

fn registers_on(decorator: &Decorator, name: &str) -> bool {
    let Expr::Call(call) = &decorator.expression else {
        return false;
    };
    let Expr::Attribute(method) = call.func.as_ref() else {
        return false;
    };
    matches!(method.value.as_ref(), Expr::Name(owner) if owner.id.as_str() == name)
}

fn hint(module: &str, name: &str, suggested: &str) -> String {
    let rename = format!("Rename {name} to {suggested}; update references, imports and exports.");
    let segment = crate::checker::rules::structure::last_segment(module);
    if suggested != NAME {
        rename
    } else if segment == NAME {
        format!(
            "{rename} Import it without an alias unless the importing module needs several routers."
        )
    } else {
        format!(
            "{rename} Where a module needs several routers, import each under an alias, such \
             as from .{segment} import {NAME} as {segment}_{NAME}."
        )
    }
}
