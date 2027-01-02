//! Lower the static subset documented by smelt/style.pyi and smelt/architecture.pyi.
use super::plan::{CallQuery, ImportQuery, Names, Origin, Plan, Query, Scope};
use super::sdk::{Bindings, Sdk, literal};
use super::words::{Subject, Vocabulary};
use crate::checker::files::is_identifier;
use crate::checker::patterns::ModulePattern;
use ruff_python_ast::{Expr, Stmt};
use ruff_python_parser::parse_module;
use ruff_text_size::Ranged;
use std::collections::HashSet;

pub(super) fn compile(
    path: &str,
    text: &str,
    plans: &mut Vec<Plan>,
    codes: &mut HashSet<String>,
) -> Result<(), String> {
    let parsed = parse_module(text).map_err(|error| format!("{path}: {error}"))?;
    let mut bindings = Bindings::default();
    let before = plans.len();
    let mut lines = text.match_indices('\n').peekable();
    let (mut line, mut start) = (1, 0);
    for stmt in &parsed.syntax().body {
        let offset = usize::from(stmt.start());
        while let Some((index, _)) = lines.next_if(|(index, _)| *index < offset) {
            line += 1;
            start = index + 1;
        }
        let at = |error: String| format!("{path}:{line}: {error}");
        match stmt {
            Stmt::ImportFrom(node) => bindings.import(node, false).map_err(at)?,
            Stmt::Assign(node) => bindings.constant(node).map_err(at)?,
            Stmt::Expr(node) => {
                let origin = Origin {
                    path: path.to_owned(),
                    line,
                    column: offset - start + 1,
                };
                let plan = declaration(&node.value, &bindings, origin).map_err(at)?;
                if !codes.insert(plan.code.clone()) {
                    return Err(at(format!("duplicate rule {}", plan.code)));
                }
                plans.push(plan);
            }
            _ => {
                return Err(at(
                    "expected an import, a constant or a static forbid/require declaration".into(),
                ));
            }
        }
    }
    if plans.len() == before {
        return Err(format!("{path}: expected at least one rule"));
    }
    Ok(())
}

fn declaration<'a>(
    expr: &'a Expr,
    bindings: &Bindings<'a>,
    origin: Origin,
) -> Result<Plan, String> {
    let Expr::Call(call) = expr else {
        return Err("expected forbid or require".into());
    };
    let verb = bindings.resolve(&call.func)?;
    if !matches!(verb, "forbid" | "require") {
        return Err("expected forbid or require".into());
    }
    let ([name, selector], [keyword]) = (&*call.arguments.args, &*call.arguments.keywords) else {
        return Err(format!("expected {verb}(name, selector, hint=...)"));
    };
    if keyword.arg.as_deref() != Some("hint") {
        return Err("expected hint=...".into());
    }
    let hint = literal(&keyword.value)?.to_owned();
    let sdk = bindings.sdk();
    let code = sdk.code(literal(name)?)?;
    let (subject, steps) = chain(selector, bindings)?;
    let (query, scope) = lower_steps(sdk, verb, subject, &steps)?;
    let mut plan = Plan::new(&code, hint, scope, query, origin)?;
    if let Some(domain) = sdk.domain {
        plan.domain = domain;
    }
    Ok(plan)
}

pub(super) type Steps<'a> = Vec<(&'a str, Vec<&'a str>)>;

pub(super) fn chain<'a>(
    selector: &'a Expr,
    bindings: &Bindings<'a>,
) -> Result<(&'a str, Steps<'a>), String> {
    let mut steps = Vec::new();
    let mut root = selector;
    while let Expr::Call(call) = root {
        let Expr::Attribute(attr) = &*call.func else {
            return Err("expected a selector method".into());
        };
        if !call.arguments.keywords.is_empty() {
            return Err("selector arguments must be positional string literals".into());
        }
        let args = bindings.strings(&call.arguments.args)?;
        steps.push((attr.attr.as_str(), args));
        root = &attr.value;
    }
    let subject = bindings.resolve(root)?;
    steps.reverse();
    Ok((subject, steps))
}

pub(super) fn lower_steps(
    sdk: &Sdk,
    verb: &str,
    subject: &str,
    steps: &Steps<'_>,
) -> Result<(Query, Scope), String> {
    if !matches!(verb, "require" | "forbid")
        || steps.iter().any(|(_, args)| {
            args.iter()
                .any(|arg| arg.trim().is_empty() || arg.contains('\0'))
        })
    {
        return Err("expected require or forbid with nonempty string arguments".into());
    }
    if !sdk.selects(subject) {
        return Err(format!("{} has no selector {subject}", sdk.module));
    }
    let mut chain: Vec<_> = steps
        .iter()
        .map(|(name, args)| (*name, args.as_slice()))
        .collect();
    let mut scope = Scope::default();
    let mut position = usize::from(!matches!(subject, "packages" | "imports"));
    while let Some(&(method, args)) = chain.get(position) {
        let name = sdk.scope(subject, method)?;
        if subject == "imports" && matches!(name, "to_package" | "to_layer" | "cross_feature") {
            position += 1;
            continue;
        }
        let slot = match name {
            "in_layer" => &mut scope.layer,
            "in_member" => &mut scope.member,
            "in_package" => &mut scope.package,
            "excluding_package" => {
                if args.is_empty() || (subject == "packages" && scope == Scope::default()) {
                    return Err(format!(
                        "use {method} with one or more names after a selector"
                    ));
                }
                for arg in args {
                    validate_scope(arg)?;
                    scope.excluded.push((*arg).to_owned());
                }
                chain.remove(position);
                continue;
            }
            _ => break,
        };
        let [value] = args else {
            return Err(format!("{method} takes one string"));
        };
        if name == "in_package" {
            validate_scope(value)?;
        }
        if slot.replace((*value).to_owned()).is_some() {
            return Err(format!("duplicate {method}"));
        }
        chain.remove(position);
    }
    let query = selector_query(verb, subject, &chain, &scope)?;
    Ok((query, scope))
}

fn validate_package(name: &str) -> Result<(), String> {
    if name.split('.').all(is_identifier) {
        Ok(())
    } else {
        Err(format!("expected a dotted package name, got {name}"))
    }
}

fn validate_scope(pattern: &str) -> Result<(), String> {
    if pattern
        .split('.')
        .all(|part| part == "*" || is_identifier(part))
    {
        Ok(())
    } else {
        Err(format!(
            "expected a dotted package name with * only for a whole segment, got {pattern}"
        ))
    }
}

fn call_location(pattern: &str) -> Result<ModulePattern, String> {
    if !pattern
        .split('.')
        .all(|part| matches!(part, "*" | "**") || is_identifier(part))
    {
        return Err(format!(
            "only_in_modules expects a dotted module pattern with whole-segment wildcards, got {pattern}"
        ));
    }
    ModulePattern::new(pattern)
}

fn import_query(verb: &str, chain: &[(&str, &[&str])]) -> Result<Query, String> {
    let mut query = ImportQuery::default();
    for &(method, args) in chain {
        match (method, args) {
            ("to_package", [name]) if query.package.is_none() => {
                validate_package(name)?;
                query.package = Some((*name).to_owned());
            }
            ("to_layer", [name]) if query.layer.is_none() => {
                query.layer = Some((*name).to_owned());
            }
            ("cross_feature", []) if !query.cross_feature => query.cross_feature = true,
            ("through", entries)
                if verb == "require"
                    && !entries.is_empty()
                    && (query.package.is_some() || query.cross_feature)
                    && query.through.is_empty() =>
            {
                for &entry in entries {
                    if entry != "." {
                        validate_package(entry)?;
                    }
                    query.through.push(entry.to_owned());
                }
            }
            _ => return Err(format!("invalid or duplicate import selector: {method}")),
        }
    }
    if verb == "require"
        && (query.through.is_empty() || chain.last().is_none_or(|step| step.0 != "through"))
    {
        return Err("require an entry point with through after to_package or cross_feature".into());
    }
    if query.package.is_none() && query.layer.is_none() && !query.cross_feature {
        return Err("select imports with to_package, to_layer or cross_feature".into());
    }
    Ok(Query::Import(query))
}

fn selector_query(
    verb: &str,
    subject: &str,
    chain: &[(&str, &[&str])],
    scope: &Scope,
) -> Result<Query, String> {
    let strings = |values: &[&str]| values.iter().map(|s| (*s).to_owned()).collect();
    let query = match (verb, subject, chain) {
        (_, "imports", _) => import_query(verb, chain)?,
        ("forbid", "comments", [("containing_words", words)]) if !words.is_empty() => {
            Query::comment_words(words)?
        }
        ("forbid", "identifiers" | "modules" | "strings", [("containing_words", words)])
            if !words.is_empty() =>
        {
            let kind = match subject {
                "identifiers" => Subject::Identifier,
                "modules" => Subject::Module,
                _ => Subject::String,
            };
            Query::Words(kind, Vocabulary::new(words)?)
        }
        (
            "require",
            "instances",
            [
                ("of", [constructor]),
                ("when_unique", []),
                ("named", [name]),
            ],
        ) if constructor.contains('.')
            && constructor.split('.').all(is_identifier)
            && is_identifier(name) =>
        {
            Query::InstanceName {
                constructor: (*constructor).to_owned(),
                name: (*name).to_owned(),
            }
        }
        (_, "calls", [("to", [name]), rest @ ..])
            if name.contains('.') && name.split('.').all(identifier) =>
        {
            let allowed = match (verb, rest) {
                ("forbid", []) => Vec::new(),
                ("require", [("only_in_modules", patterns)]) if !patterns.is_empty() => patterns
                    .iter()
                    .copied()
                    .map(call_location)
                    .collect::<Result<_, _>>()?,
                _ => {
                    return Err(
                        "forbid a call selector or require .only_in_modules('pattern', ...)".into(),
                    );
                }
            };
            Query::ImportedCall(CallQuery {
                target: (*name).to_owned(),
                allowed,
            })
        }
        (_, "classes", [(kind @ ("named" | "name_ends_with"), values), rest @ ..])
            if !values.is_empty() =>
        {
            let names = match *kind {
                "named" if values.iter().all(|s| identifier(s)) => Names::Exact(strings(values)),
                "name_ends_with" => Names::Suffix(strings(values)),
                _ => return Err("named takes Python class names".into()),
            };
            let required_async_method = match (verb, rest) {
                ("forbid", []) => None,
                ("require", [("method", [method]), ("is_async", [])]) if identifier(method) => {
                    Some((*method).to_owned())
                }
                _ => {
                    return Err(
                        "forbid a class selector or require .method('name').is_async()".into(),
                    );
                }
            };
            Query::Class {
                names,
                required_async_method,
            }
        }
        ("require", "packages", [("files", files)])
            if *scope != Scope::default() && !files.is_empty() =>
        {
            if files
                .iter()
                .any(|file| !file.strip_suffix(".py").is_some_and(identifier))
            {
                return Err("files takes direct Python filenames like 'router.py'".into());
            }
            Query::PackageFiles(strings(files))
        }
        _ => {
            return Err(format!(
                "invalid {verb} selector for {subject}: check the method names and arguments"
            ));
        }
    };
    Ok(query)
}

fn identifier(value: &str) -> bool {
    value.starts_with(|c: char| c == '_' || c.is_alphabetic())
        && value.chars().all(|c| c == '_' || c.is_alphanumeric())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sdk_lowers_to_a_syntax_independent_plan() {
        let text = "from smelt.rules import classes, require\nrequire('project/handler', classes.name_ends_with('Handler').in_layer('app').method('handle').is_async(), hint='Use async def.')";
        let mut plans = Vec::new();
        compile("rules.py", text, &mut plans, &mut HashSet::new()).unwrap();
        assert_eq!(
            plans,
            vec![Plan {
                pack: None,
                origin: Origin {
                    path: "rules.py".into(),
                    line: 2,
                    column: 1
                },
                domain: crate::checker::settings::RuleDomain::Style,
                code: "project/handler".into(),
                hint: "Use async def.".into(),
                scope: Scope {
                    layer: Some("app".into()),
                    ..Scope::default()
                },
                query: Query::Class {
                    names: Names::Suffix(vec!["Handler".into()]),
                    required_async_method: Some("handle".into())
                },
            }]
        );
    }
}
