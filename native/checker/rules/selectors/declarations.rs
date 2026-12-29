use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, direct_import_bindings, qualified_name,
};
use crate::checker::project_rules::pack::Separation;

use crate::checker::analysis::nodes::assigned_call;
use crate::checker::files::SourceFile;
use crate::checker::rules::structure::{StructureContext, StructureFinding, named};
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Expr, ExprCall, Stmt, StmtClassDef};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::collections::{HashMap, HashSet};

pub fn check_models(context: &StructureContext<'_>, rule: &Separation) -> Vec<StructureFinding> {
    let mut routers = router_modules(context, rule).peekable();
    if routers.peek().is_none() {
        return Vec::new();
    }
    let models = ModelAncestry {
        sources: context
            .sources
            .iter()
            .map(|&(source, parsed)| (source.module.as_str(), (source, parsed)))
            .collect(),
    };
    let mut found = Vec::new();
    for (source, parsed, scope) in routers {
        for statement in &parsed.module().body {
            if let Stmt::ClassDef(class) = statement
                && models.derives_from(class, source, &scope, &rule.bases)
            {
                let name = class.name.as_str();
                found.push(finding(
                    context,
                    (source, parsed),
                    parsed.class_start(class),
                    name,
                    &rule.class_kind,
                    &rule.class_file,
                    &rule.description,
                ));
            }
        }
    }
    found
}

pub fn check_errors(context: &StructureContext<'_>, rule: &Separation) -> Vec<StructureFinding> {
    let mut found = Vec::new();
    for (source, parsed, scope) in router_modules(context, rule) {
        for statement in &parsed.module().body {
            if let Some((name, call)) = assigned_call(statement)
                && matches_constructor(call, &scope.imports, &rule.factories)
            {
                found.push(finding(
                    context,
                    (source, parsed),
                    statement.start(),
                    name,
                    &rule.value_kind,
                    &rule.value_file,
                    &rule.description,
                ));
            }
        }
    }
    found
}

fn router_modules<'a>(
    context: &StructureContext<'a>,
    rule: &Separation,
) -> impl Iterator<Item = (&'a SourceFile, &'a ParsedSource, Scope<'a>)> {
    context.sources.iter().filter_map(|&(source, parsed)| {
        let scope = Scope::new(source, parsed)?;
        parsed
            .module()
            .body
            .iter()
            .filter_map(assigned_call)
            .any(|(_, call)| matches_constructor(call, &scope.imports, &rule.constructors))
            .then_some((source, parsed, scope))
    })
}

fn matches_constructor(call: &ExprCall, imports: &Names<'_>, names: &[String]) -> bool {
    qualified_name(&call.func, imports).is_some_and(|name| names.contains(&name))
}

struct Scope<'a> {
    imports: Names<'a>,
    counts: BindingCounts<'a>,
}

impl<'a> Scope<'a> {
    fn new(source: &SourceFile, parsed: &'a ParsedSource) -> Option<Self> {
        let module = parsed.module();
        let counts = BindingCounts::new(module, Coverage::Full);
        if counts.get("*") > 0 {
            return None;
        }
        let mut imports = direct_import_bindings(module, &source.module, source.is_package);
        imports.retain(|name, _| counts.get(name) == 1);
        Some(Self { imports, counts })
    }

    fn bases(&self, class: &StmtClassDef, module: &str) -> Vec<String> {
        class
            .bases()
            .iter()
            .filter_map(|base| {
                let base = match base {
                    Expr::Subscript(node) => node.value.as_ref(),
                    other => other,
                };
                qualified_name(base, &self.imports).or_else(|| match base {
                    Expr::Name(name) if self.counts.get(name.id.as_str()) == 1 => {
                        Some(format!("{module}.{}", name.id))
                    }
                    _ => None,
                })
            })
            .collect()
    }
}

struct ModelAncestry<'a> {
    sources: HashMap<&'a str, (&'a SourceFile, &'a ParsedSource)>,
}

impl ModelAncestry<'_> {
    fn derives_from(
        &self,
        class: &StmtClassDef,
        source: &SourceFile,
        scope: &Scope<'_>,
        bases: &[String],
    ) -> bool {
        let mut pending = scope.bases(class, &source.module);
        let mut seen = HashSet::new();
        while let Some(base) = pending.pop() {
            if bases.contains(&base) {
                return true;
            }
            if seen.insert(base.clone())
                && let Some((module, symbol)) = base.rsplit_once('.')
            {
                pending.extend(self.project_bases(module, symbol).unwrap_or_default());
            }
        }
        false
    }

    fn project_bases(&self, module: &str, symbol: &str) -> Option<Vec<String>> {
        let &(source, parsed) = self.sources.get(module)?;
        let scope = Scope::new(source, parsed)?;
        if scope.counts.get(symbol) != 1 {
            return None;
        }
        if let Some(import) = scope.imports.get(symbol) {
            return Some(vec![import.clone()]);
        }
        let class = parsed.module().body.iter().find_map(|stmt| match stmt {
            Stmt::ClassDef(class) if class.name.as_str() == symbol => Some(class),
            _ => None,
        })?;
        Some(scope.bases(class, module))
    }
}

fn finding(
    context: &StructureContext<'_>,
    (source, parsed): (&SourceFile, &ParsedSource),
    offset: TextSize,
    name: &str,
    kind: &str,
    file: &str,
    description: &str,
) -> StructureFinding {
    let (line, column) = parsed.text.position(usize::from(offset));
    StructureFinding {
        message: format!("{kind} {name} is defined in a {description} module"),
        position: Some((line, column + 1)),
        expected: json!({"name": name, "module": file}),
        hint: format!("Define {name} in {file} and import it into this module."),
        ..named(context, &source.module, source.path.clone())
    }
}
