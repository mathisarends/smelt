//! Build a manifest from static library declarations. No Python evaluation.
use super::sdk::{Bindings, literal};
use super::{Query, pack, python};
use ruff_python_ast::{Arguments, Expr, ExprCall, Number, Stmt};
use ruff_python_parser::parse_module;
use ruff_text_size::Ranged;
use serde_json::{Map, Value, json};
use std::collections::HashSet;

type Object = Map<String, Value>;

const SELECTORS: [&str; 5] = [
    "instance_name",
    "decorator_keywords",
    "redundant_response",
    "separate_declarations",
    "forwarding_factory",
];

pub(super) fn build(path: &str, text: &str) -> Result<Value, String> {
    let parsed = parse_module(text).map_err(|error| format!("{path}: {error}"))?;
    let mut bindings = Bindings::default();
    let mut binding = None;
    let mut manifest = json!({});
    let mut rules = Vec::new();
    let mut names = HashSet::new();
    let mut lines = text.match_indices('\n').peekable();
    let mut line = 1;
    for stmt in &parsed.syntax().body {
        while lines
            .next_if(|(i, _)| *i < usize::from(stmt.start()))
            .is_some()
        {
            line += 1;
        }
        let at = |error: String| format!("{path}:{line}: {error}");
        match stmt {
            Stmt::ImportFrom(node) if binding.is_none() => {
                bindings.import(node, true).map_err(at)?;
            }
            Stmt::Assign(node) if matches!(*node.value, Expr::Tuple(_)) => {
                bindings.constant(node).map_err(at)?;
            }
            Stmt::Assign(node) if binding.is_none() => {
                let ([Expr::Name(target)], Expr::Call(call)) = (&*node.targets, &*node.value)
                else {
                    return Err(at("assign RulePack to a single name".into()));
                };
                if bindings.resolve(&node.targets[0]).is_ok() {
                    return Err(at("assign RulePack to a new name".into()));
                }
                let namespace = namespace(call, &bindings).map_err(at)?;
                let fields = keywords("RulePack", &call.arguments, &bindings).map_err(at)?;
                manifest = match bindings.sdk().domain {
                    Some(domain) => json!({"format": 2, "namespace": namespace, "domain": domain}),
                    None => json!({"format": 1, "namespace": namespace}),
                };
                for (key, value) in fields {
                    if !matches!(
                        key.as_str(),
                        "handlers" | "annotation_wrappers" | "wiring_bases"
                    ) {
                        return Err(at(format!("unexpected RulePack option {key}")));
                    }
                    manifest[&key] = value;
                }
                binding = Some((target.id.as_str(), namespace));
            }
            Stmt::Expr(node) => {
                let Some((target, namespace)) = binding else {
                    return Err(at("assign a RulePack before declaring rules".into()));
                };
                let rule = declaration(&node.value, target, &bindings, namespace).map_err(at)?;
                if !names.insert(rule["name"].clone()) {
                    return Err(at(format!("duplicate rule {}", rule["name"])));
                }
                rules.push(rule);
            }
            _ => {
                return Err(at(
                    "expected an import, a constant, one RulePack assignment or a rule declaration"
                        .into(),
                ));
            }
        }
    }
    if binding.is_none() || rules.is_empty() {
        return Err(format!(
            "{path}: expected one RulePack with at least one rule"
        ));
    }
    manifest["rules"] = Value::Array(rules);
    // Validate the exact data the consuming checker will read before writing anything.
    pack::compile(
        path,
        &manifest.to_string(),
        &mut Vec::new(),
        &mut HashSet::new(),
    )
    .map_err(|error| format!("{path}: {error}"))?;
    Ok(json!({"manifest":manifest}))
}

fn namespace<'a>(call: &'a ExprCall, bindings: &Bindings<'a>) -> Result<&'a str, String> {
    if bindings.resolve(&call.func)? == "RulePack"
        && let [value] = &*call.arguments.args
    {
        return literal(value);
    }
    Err("expected RulePack(namespace, ...)".into())
}

fn declaration<'a>(
    expr: &'a Expr,
    binding: &str,
    bindings: &Bindings<'a>,
    namespace: &str,
) -> Result<Value, String> {
    let Expr::Call(call) = expr else {
        return Err(format!("expected {binding}.require or {binding}.forbid"));
    };
    let Expr::Attribute(attr) = &*call.func else {
        return Err(format!("declare a rule on {binding}"));
    };
    let verb = attr.attr.as_str();
    if !matches!(&*attr.value, Expr::Name(name) if name.id.as_str() == binding)
        || !matches!(verb, "require" | "forbid")
    {
        return Err(format!("expected {binding}.require or {binding}.forbid"));
    }
    let [name, expression] = &*call.arguments.args else {
        return Err(format!(
            "expected {binding}.{verb}(name, selector, hint=...)"
        ));
    };
    let name = literal(name)?;
    let mut doc = keywords(verb, &call.arguments, bindings)?;
    let roots = doc.shift_remove("imports");
    let Some(Value::String(hint)) = doc.get("canonical").cloned() else {
        return Err("expected hint=...".into());
    };
    doc.entry("summary").or_insert_with(|| json!(hint));
    doc.entry("fix").or_insert_with(|| json!(hint));
    let selector = selector(verb, expression, bindings, &hint)?;
    let roots = match roots {
        Some(roots) => roots,
        None => inferred_roots(&selector, namespace),
    };
    Ok(json!({"name": name, "imports": roots, "doc": doc, "selector": selector}))
}

fn inferred_roots(selector: &Value, namespace: &str) -> Value {
    let target = match selector["subject"].as_str() {
        Some("calls" | "instances") => &selector["steps"][0][1][0],
        _ => &selector["base"],
    };
    let names = selector["constructors"]
        .as_array()
        .into_iter()
        .flatten()
        .chain([target]);
    let mut roots = Vec::new();
    for name in names.filter_map(Value::as_str) {
        let root = name.split('.').next().unwrap();
        if !roots.contains(&root) {
            roots.push(root);
        }
    }
    if roots.is_empty() {
        return json!([namespace.replace('-', "_")]);
    }
    json!(roots)
}

fn selector<'a>(
    verb: &str,
    expression: &'a Expr,
    bindings: &Bindings<'a>,
    hint: &str,
) -> Result<Value, String> {
    if let Expr::Call(call) = expression
        && matches!(&*call.func, Expr::Name(_))
    {
        let name = bindings.resolve(&call.func)?;
        if verb != "require" || !SELECTORS.contains(&name) {
            return Err(format!("unsupported selector {name} for {verb}"));
        }
        let mut fields = object(name, call, bindings)?;
        if fields.contains_key("kind") || fields.contains_key("hint") {
            return Err(
                "set the hint on the rule and use the selector constructor to choose its kind"
                    .into(),
            );
        }
        fields.shift_insert(0, "kind".into(), json!(name.replace('_', "-")));
        return Ok(Value::Object(fields));
    }
    let (subject, steps) = python::chain(expression, bindings)?;
    let (query, scope) = python::lower_steps(bindings.sdk(), verb, subject, &steps)?;
    if let Query::InstanceName { constructor, name } = query
        && scope == super::plan::Scope::default()
    {
        return Ok(json!({
            "kind": "instance-name",
            "constructors": [constructor],
            "name": name,
            "hint": hint,
        }));
    }
    Ok(json!({"kind": "project", "verb": verb, "subject": subject, "steps": steps}))
}

fn object<'a>(name: &str, call: &'a ExprCall, bindings: &Bindings<'a>) -> Result<Object, String> {
    if !call.arguments.args.is_empty() {
        return Err("use named arguments for selector options".into());
    }
    keywords(name, &call.arguments, bindings)
}

fn keywords<'a>(
    owner: &str,
    arguments: &'a Arguments,
    bindings: &Bindings<'a>,
) -> Result<Object, String> {
    let mut fields = Object::new();
    for keyword in &arguments.keywords {
        let key = keyword.arg.as_deref().ok_or("unpacking is not allowed")?;
        if key == "required" && owner != "decorator_keywords" {
            return Err(format!("unexpected required option on {owner}"));
        }
        let value = match (key, &keyword.value) {
            ("handlers", expr) if owner == "RulePack" => nested("Handlers", expr, bindings)?,
            ("keywords", expr) if owner == "redundant_response" => {
                nested("ResponseKeywords", expr, bindings)?
            }
            (_, Expr::StringLiteral(_)) => json!(literal(&keyword.value)?),
            (_, Expr::BooleanLiteral(item)) => json!(item.value),
            (_, Expr::NumberLiteral(item)) => {
                let Number::Int(number) = &item.value else {
                    return Err("expected an integer".into());
                };
                json!(
                    number
                        .to_string()
                        .parse::<u32>()
                        .map_err(|_| "invalid integer")?
                )
            }
            (_, Expr::Tuple(items)) => sequence(key, &items.elts, bindings)?,
            (_, Expr::List(items)) => sequence(key, &items.elts, bindings)?,
            _ => return Err(format!("expected a static value for {key}")),
        };
        let key = match (owner, key) {
            ("require" | "forbid", "canonical") => {
                return Err("use hint for the canonical instruction".into());
            }
            ("require" | "forbid", "hint") => "canonical",
            _ => key,
        };
        if fields.insert(key.into(), value).is_some() {
            return Err(format!("duplicate option {key}"));
        }
    }
    Ok(fields)
}

fn sequence<'a>(key: &str, items: &'a [Expr], bindings: &Bindings<'a>) -> Result<Value, String> {
    let values = items
        .iter()
        .map(|item| {
            if key == "required" {
                nested("Keyword", item, bindings)
            } else {
                Ok(json!(literal(item)?))
            }
        })
        .collect::<Result<Vec<_>, String>>()?;
    Ok(Value::Array(values))
}

fn nested<'a>(expected: &str, expr: &'a Expr, bindings: &Bindings<'a>) -> Result<Value, String> {
    if let Expr::Call(call) = expr
        && bindings.resolve(&call.func)? == expected
    {
        return object(expected, call, bindings).map(Value::Object);
    }
    Err(format!("expected {expected}(...)"))
}
