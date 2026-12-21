//! Group complete explicit enum definitions and attach proven direct conversions.
use super::enum_values::explicit_enums;
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{BindingCounts, Coverage, dotted_name, root_name};
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashMap};

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let mut groups = BTreeMap::new();
    for (members, name, file, line) in explicit_enums(context) {
        groups
            .entry(members)
            .or_insert_with(Vec::new)
            .push((name, file, line));
    }
    groups.retain(|_, group| group.len() > 1);
    if groups.is_empty() {
        return Vec::new();
    }
    let mut identities = HashMap::new();
    for (i, group) in groups.values().enumerate() {
        for (name, _, _) in group {
            identities.insert(name.as_str(), i);
        }
    }
    let mut evidence = vec![Vec::new(); groups.len()];
    for (module, (file, parsed)) in context.sources.iter().enumerate() {
        let mut calls = Conversions {
            module,
            parsed,
            path: &file.path,
            definitions: context.definitions(),
            identities: &identities,
            bindings: BindingCounts::new(parsed.module(), Coverage::Full),
            parameters: HashMap::new(),
            evidence: &mut evidence,
        };
        for statement in walk_statements(parsed.module()) {
            let Stmt::FunctionDef(function) = statement else {
                continue;
            };
            let counts = BindingCounts::of_statements([statement]);
            let params = &function.parameters;
            calls.parameters.clear();
            for param in params
                .posonlyargs
                .iter()
                .chain(&params.args)
                .chain(&params.kwonlyargs)
            {
                let name = param.parameter.name.as_str();
                if counts.get(name) == 1
                    && let Some(annotation) = param.parameter.annotation.as_deref()
                    && let Some(source) = calls.identity(annotation)
                {
                    calls.parameters.insert(name, source);
                }
            }
            if !calls.parameters.is_empty() {
                calls.visit_body(&function.body);
            }
        }
    }
    groups
        .into_iter()
        .zip(evidence)
        .map(|((members, group), mut conversions)| {
            let (_, file, line) = &group[0];
            let definitions: Vec<_> = group
                .iter()
                .map(|(name, file, line)| json!({"enum": name, "path": file.path, "line": line}))
                .collect();
            conversions.sort_by_key(|c| {
                (
                    c["path"].as_str().unwrap_or_default().to_owned(),
                    c["line"].as_u64(),
                )
            });
            let message = format!(
                "{} StrEnums share all {} member names and values ({} direct conversions)",
                group.len(),
                members.len(),
                conversions.len()
            );
            let hint = "Review behavior, schema and layer boundaries before sharing a type. \
                    Otherwise keep a tested, explicit mapping.";
            StructureFinding {
                message,
                path: file.path.clone(),
                position: Some((*line, 1)),
                source_module: Some(file.module.clone()),
                expected: json!({
                    "members": members,
                    "definitions": definitions,
                    "conversions": conversions,
                }),
                hint: hint.to_owned(),
                ..StructureFinding::default()
            }
        })
        .collect()
}

struct Conversions<'a, 'b> {
    module: usize,
    parsed: &'a ParsedSource,
    path: &'a str,
    definitions: &'b Definitions<'a>,
    bindings: BindingCounts<'a>,
    identities: &'b HashMap<&'b str, usize>,
    parameters: HashMap<&'a str, String>,
    evidence: &'b mut [Vec<Value>],
}

impl Conversions<'_, '_> {
    fn identity(&self, expr: &Expr) -> Option<String> {
        dotted_name(expr)?;
        if self.bindings.get("*") > 0 || self.bindings.get(root_name(expr)?) != 1 {
            return None;
        }
        let name = self.definitions.qualified(self.module, expr)?;
        self.identities.contains_key(name.as_str()).then_some(name)
    }
}

impl<'a> Visitor<'a> for Conversions<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        if !matches!(statement, Stmt::FunctionDef(_) | Stmt::ClassDef(_)) {
            visitor::walk_stmt(self, statement);
        }
    }
    fn visit_expr(&mut self, expr: &'a Expr) {
        if let Expr::Call(call) = expr
            && let [arg] = &*call.arguments.args
            && call.arguments.keywords.is_empty()
            && let Expr::Name(name) = match arg {
                Expr::Attribute(attr) if attr.attr.as_str() == "value" => attr.value.as_ref(),
                other => other,
            }
            && let Some(source) = self.parameters.get(name.id.as_str())
            && let Some(target) = self.identity(&call.func)
            && source != &target
            && self.identities[source.as_str()] == self.identities[target.as_str()]
        {
            let (line, col) = self.parsed.text.position(usize::from(call.start()));
            self.evidence[self.identities[source.as_str()]].push(json!({
                "path": self.path, "line": line, "column": col+1,
                "source": source, "target": target
            }));
        }
        visitor::walk_expr(self, expr);
    }
}
