//! dishka/redundant-provider: `dishka/redundant-provider`.
use crate::checker::analysis::bindings::{BindingCounts, Coverage, Names};
use crate::checker::analysis::definitions::{Definition, Definitions};
use crate::checker::analysis::unparse::{unparse, unparse_keyword};
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use rayon::prelude::*;
use ruff_python_ast::{Expr, ExprCall, Keyword, ModModule, Parameter, Stmt, StmtFunctionDef};
use serde_json::json;
use std::collections::HashSet;

const OPTIONS: [&str; 4] = ["scope", "cache", "provides", "override"];

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    (0..context.sources.len())
        .into_par_iter()
        .flat_map_iter(|source| in_module(context, source))
        .collect()
}

fn in_module(context: &StructureContext<'_>, source: usize) -> Vec<StructureFinding> {
    let module = context.sources[source].1.module();
    let bindings = dishka_bindings(module);
    let mut found = Vec::new();
    for statement in &module.body {
        let Stmt::ClassDef(owner) = statement else {
            continue;
        };
        let [base] = owner.bases() else {
            continue;
        };
        if !owner.decorator_list.is_empty()
            || qualified(base, &bindings).as_deref() != Some("dishka.Provider")
        {
            continue;
        }
        for member in &owner.body {
            let Stmt::FunctionDef(node) = member else {
                continue;
            };
            if let Some(violation) =
                candidate(context, source, owner.name.as_str(), node, &bindings)
            {
                found.push(violation);
            }
        }
    }
    found
}

fn candidate(
    context: &StructureContext<'_>,
    module: usize,
    owner: &str,
    node: &StmtFunctionDef,
    bindings: &Names<'_>,
) -> Option<StructureFinding> {
    let ([decorator], [Stmt::Return(returned)], false) = (
        node.decorator_list.as_slice(),
        node.body.as_slice(),
        node.is_async,
    ) else {
        return None;
    };
    let Expr::Call(call) = returned.value.as_deref()? else {
        return None;
    };
    let (marker, options): (&Expr, &[Keyword]) = match &decorator.expression {
        Expr::Call(item) => {
            if !item.arguments.args.is_empty() {
                return None;
            }
            (&item.func, &item.arguments.keywords)
        }
        other => (other, &[]),
    };
    if qualified(marker, bindings).as_deref() != Some("dishka.provide")
        || options.iter().any(|option| {
            option
                .arg
                .as_ref()
                .is_none_or(|name| !OPTIONS.contains(&name.as_str()))
        })
    {
        return None;
    }
    let parameters = dependencies(node).filter(|params| !params.is_empty())?;
    let returns = node.returns.as_deref()?;
    if !matches!(returns, Expr::Name(_) | Expr::Attribute(_)) {
        return None;
    }
    let (file, parsed) = context.sources[module];
    let source = parsed.text.text.as_str();
    let constructor = unparse(source, &call.func);
    let dependencies: Vec<_> = parameters.iter().map(|p| p.name.as_str()).collect();
    if !forwards_all(call, &dependencies)
        || !same_dependencies(context.definitions(), module, call, &parameters)
    {
        return None;
    }
    let mut arguments = vec![constructor.clone()];
    arguments.extend(options.iter().map(|option| unparse_keyword(source, option)));
    if !options
        .iter()
        .any(|option| option.arg.as_ref().is_some_and(|name| name == "provides"))
    {
        arguments.push(format!("provides={}", unparse(source, returns)));
    }
    let registration = format!("{}({})", unparse(source, marker), arguments.join(", "));
    let name = node.name.as_str();
    let position = parsed
        .text
        .position(usize::from(parsed.function_start(node)));
    Some(StructureFinding {
        message: format!("{owner}.{name} only forwards the dependencies of {constructor}"),
        position: Some((position.0, position.1 + 1)),
        path: file.path.clone(),
        source_module: Some(file.module.clone()),
        expected: json!({
            "class": owner,
            "method": name,
            "constructor": constructor,
            "dependencies": dependencies,
            "suggested_registration": registration,
            "automatic_rewrite": false,
        }),
        hint: format!("Register {name} = {registration} and preserve the provider scope."),
        ..StructureFinding::default()
    })
}

fn dependencies(node: &StmtFunctionDef) -> Option<Vec<&Parameter>> {
    let signature = &node.parameters;
    if !signature.posonlyargs.is_empty()
        || signature.vararg.is_some()
        || signature.kwarg.is_some()
        || signature
            .args
            .iter()
            .chain(&signature.kwonlyargs)
            .any(|item| item.default.is_some())
        || signature
            .args
            .first()
            .is_none_or(|first| first.parameter.name.as_str() != "self")
    {
        return None;
    }
    let parameters: Vec<_> = signature.args[1..]
        .iter()
        .chain(&signature.kwonlyargs)
        .map(|item| &item.parameter)
        .collect();
    parameters
        .iter()
        .all(|item| item.annotation.is_some())
        .then_some(parameters)
}

/// Registering a class also asks Dishka for omitted defaults and for the exact
/// constructor types, even when the provider supplies compatible subtypes.
fn same_dependencies(
    definitions: &Definitions<'_>,
    module: usize,
    call: &ExprCall,
    parameters: &[&Parameter],
) -> bool {
    let Some(target) = definitions
        .attribute_path(module, &call.func)
        .and_then(|name| definitions.get(&name))
    else {
        return false;
    };
    let Definition::Class(class) = target.definition else {
        return false;
    };
    let mut constructors = class.body.iter().filter_map(|statement| {
        statement
            .as_function_def_stmt()
            .filter(|method| method.name.as_str() == "__init__")
    });
    let Some(init) = constructors.next() else {
        return false;
    };
    if constructors.next().is_some() || !init.decorator_list.is_empty() || init.is_async
        || !class.decorator_list.is_empty() || class.body.iter().any(|statement| {
            matches!(statement, Stmt::FunctionDef(method) if method.name.as_str() == "__new__")
        }) {
        return false;
    }
    let Some(required) = dependencies(init) else {
        return false;
    };
    let positional = call.arguments.args.len();
    if required.len() != parameters.len() || positional >= init.parameters.args.len() {
        return false;
    }
    parameters.iter().enumerate().all(|(index, given)| {
        let expected = if index < positional {
            required[index]
        } else {
            let Some(expected) = required[positional..]
                .iter()
                .find(|p| p.name.as_str() == given.name.as_str())
            else {
                return false;
            };
            *expected
        };
        match (given.annotation.as_deref(), expected.annotation.as_deref()) {
            (Some(left), Some(right)) => same_type(definitions, module, left, target.module, right),
            _ => false,
        }
    })
}

fn same_type(definitions: &Definitions<'_>, a: usize, left: &Expr, b: usize, right: &Expr) -> bool {
    match (left, right) {
        (Expr::Subscript(x), Expr::Subscript(y)) => {
            same_type(definitions, a, &x.value, b, &y.value)
                && same_type(definitions, a, &x.slice, b, &y.slice)
        }
        (Expr::Tuple(x), Expr::Tuple(y)) => {
            x.elts.len() == y.elts.len()
                && x.elts
                    .iter()
                    .zip(&y.elts)
                    .all(|(l, r)| same_type(definitions, a, l, b, r))
        }
        (Expr::Name(_) | Expr::Attribute(_), Expr::Name(_) | Expr::Attribute(_)) => definitions
            .qualified(a, left)
            .is_some_and(|name| definitions.qualified(b, right).as_ref() == Some(&name)),
        _ => false,
    }
}

fn forwards_all(call: &ExprCall, dependencies: &[&str]) -> bool {
    let mut positional = Vec::with_capacity(call.arguments.args.len());
    for argument in &call.arguments.args {
        let Expr::Name(name) = argument else {
            return false;
        };
        positional.push(name.id.as_str());
    }
    if positional.len() > dependencies.len() || positional != dependencies[..positional.len()] {
        return false;
    }
    let mut forwarded = positional;
    for keyword in &call.arguments.keywords {
        let (Some(argument), Expr::Name(value)) = (&keyword.arg, &keyword.value) else {
            return false;
        };
        if argument.as_str() != value.id.as_str() {
            return false;
        }
        forwarded.push(argument.as_str());
    }
    forwarded.len() == dependencies.len()
        && forwarded.iter().collect::<HashSet<_>>() == dependencies.iter().collect::<HashSet<_>>()
}

fn qualified(node: &Expr, bindings: &Names<'_>) -> Option<String> {
    match node {
        Expr::Name(item) => bindings.get(item.id.as_str()).cloned(),
        Expr::Attribute(item) => {
            let Expr::Name(owner) = item.value.as_ref() else {
                return None;
            };
            bindings
                .get(owner.id.as_str())
                .map(|root| format!("{root}.{}", item.attr))
        }
        _ => None,
    }
}

fn dishka_bindings(module: &ModModule) -> Names<'_> {
    let mut result = Names::new();
    for statement in &module.body {
        match statement {
            Stmt::Import(node) => {
                for alias in &node.names {
                    if alias.name.as_str() == "dishka" {
                        let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                        result.insert(local, "dishka".to_owned());
                    }
                }
            }
            Stmt::ImportFrom(node)
                if node.level == 0 && node.module.as_ref().is_some_and(|name| name == "dishka") =>
            {
                for alias in &node.names {
                    let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    result.insert(local, format!("dishka.{}", alias.name));
                }
            }
            _ => {}
        }
    }
    if result.is_empty() {
        return result;
    }
    let bound = BindingCounts::new(module, Coverage::Full);
    if bound.get("*") > 0 {
        return Names::new();
    }
    result.retain(|name, _| bound.get(name) == 1);
    result
}
