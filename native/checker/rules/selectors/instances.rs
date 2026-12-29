use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, qualified_name,
};

use crate::checker::analysis::nodes::assigned_call;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::{Decorator, Expr, ModModule, Stmt};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;

pub(in crate::checker::rules) struct Binding<'a> {
    pub name: &'a str,
    pub start: TextSize,
    pub suggested: String,
}

pub fn check(
    input: &RuleInput<'_>,
    constructors: &[String],
    role: &str,
    decorates: bool,
    prefix_only: bool,
) -> Vec<Violation> {
    candidate(input, constructors, role, decorates, prefix_only)
        .into_iter()
        .collect()
}
fn candidate(
    input: &RuleInput<'_>,
    constructors: &[String],
    role: &str,
    decorates: bool,
    prefix_only: bool,
) -> Option<Violation> {
    let module = input.parsed.module();
    let counts = BindingCounts::new(module, Coverage::Direct);
    let Binding {
        name,
        start,
        suggested,
    } = unique_binding(input, module, &counts, role, |constructor| {
        constructors.iter().any(|c| c == constructor)
    })?;
    if prefix_only
        && !name
            .trim_start_matches('_')
            .strip_suffix(role)
            .is_some_and(|s| s.ends_with('_'))
    {
        return None;
    }
    if decorates && !declares_endpoints(module, name) {
        return None;
    }
    let (line, column) = input.place(start);
    Some(input.violation(Finding {
        message: format!("the module's only {role} is named {name} instead of {suggested}"),
        line,
        column,
        end_line: None,
        end_column: None,
        expected: json!({
            "name": name,
            "suggested_name": suggested,
            "automatic_rename": false,
        }),
        hint: hint(&input.source.module, name, &suggested, role),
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
/// An instance used only for composition declares none. It often sits next to an import of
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

fn hint(module: &str, name: &str, suggested: &str, role: &str) -> String {
    let rename = format!("Rename {name} to {suggested}; update references, imports and exports.");
    let segment = crate::checker::rules::structure::last_segment(module);
    if suggested != role {
        rename
    } else if segment == role {
        format!(
            "{rename} Import it without an alias unless the importing module needs several {role}s."
        )
    } else {
        format!(
            "{rename} Where a module needs several {role}s, import each under an alias, such \
             as from .{segment} import {role} as {segment}_{role}."
        )
    }
}
