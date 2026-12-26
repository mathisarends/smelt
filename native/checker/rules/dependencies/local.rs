//! Check the same lexical scopes as Ruff PLC0415. A function can defer
//! an optional dependency, including through an eager project adapter.
use super::GraphContext;
use crate::checker::analysis::namespace::resolve_relative;
use crate::checker::files::SourceFile;
use crate::checker::patterns::is_within;
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

pub(super) fn check(rule: &CatalogRule, context: &GraphContext<'_>) -> Vec<Violation> {
    let optional = Optional::new(context);
    let mut found = Vec::new();
    for (source, parsed) in context.sources.iter().chain(context.test_sources) {
        let mut scan = LocalImports {
            source,
            parsed,
            context,
            optional: &optional,
            rule,
            found: &mut found,
            local: false,
            deferred: false,
        };
        scan.visit_body(&parsed.module().body);
    }
    found
}

struct Optional<'a> {
    roots: Vec<&'a str>,
    modules: HashSet<&'a str>,
}

impl<'a> Optional<'a> {
    /// Walk backwards once from all extras. A conditional import, a typing
    /// guard or a second local import cannot justify delaying the caller.
    fn new(context: &GraphContext<'a>) -> Self {
        let roots = context
            .request
            .architecture
            .optional_imports
            .iter()
            .flat_map(|policy| policy.imports.iter().map(String::as_str))
            .collect();
        let mut result = Self {
            roots,
            modules: HashSet::new(),
        };
        if result.roots.is_empty() {
            return result;
        }
        let mut incoming = HashMap::<&str, Vec<&str>>::new();
        let mut pending = Vec::new();
        for edge in context
            .imports
            .all_imports()
            .filter(|edge| edge.eager && !edge.type_checking)
        {
            for target in std::iter::once(edge).chain(context.imports.activated_by(edge)) {
                if target.external {
                    if target.names.iter().any(|name| result.external(name)) {
                        pending.push(edge.importer.as_str());
                    }
                } else {
                    incoming
                        .entry(&target.imported)
                        .or_default()
                        .push(&edge.importer);
                }
            }
        }
        while let Some(module) = pending.pop() {
            if result.modules.insert(module)
                && let Some(callers) = incoming.get(module)
            {
                pending.extend(callers);
            }
        }
        result
    }

    fn external(&self, name: &str) -> bool {
        self.roots.iter().any(|root| is_within(name, root))
    }
}

struct LocalImports<'a, 'b> {
    context: &'b GraphContext<'a>,
    source: &'a SourceFile,
    parsed: &'a ParsedSource,
    optional: &'b Optional<'a>,
    rule: &'b CatalogRule,
    found: &'b mut Vec<Violation>,
    local: bool,
    deferred: bool,
}

impl LocalImports<'_, '_> {
    fn explained(&self, module: &str, from: Option<&str>) -> bool {
        if !self.deferred {
            return false;
        }
        if self.context.files.sources.contains_key(module) {
            return self.optional.modules.contains(module);
        }
        if let Some(base) = from
            && self.context.files.sources.contains_key(base)
        {
            return self.optional.modules.contains(base)
                || self
                    .context
                    .imports
                    .lazy_target(base, module)
                    .is_some_and(|edge| {
                        if edge.external {
                            edge.names.iter().any(|name| self.optional.external(name))
                        } else {
                            self.optional.modules.contains(edge.imported.as_str())
                        }
                    });
        }
        self.optional.external(module)
    }

    fn report(&mut self, stmt: &Stmt, target: &str) {
        let (line, column) = self.parsed.text.position(usize::from(stmt.start()));
        let (end_line, end_column) = self.parsed.text.position(usize::from(stmt.end()));
        let module = &self.source.module;
        let info = self.context.model.info(module);
        self.found.push(Violation {
            code: self.rule.code.clone(),
            rule: self.rule.name.clone(),
            category: self.rule.category.clone(),
            message: format!("{target} is imported outside module scope"),
            path: self.source.path.clone(),
            line: Some(line), column: Some(column + 1),
            end_line: Some(end_line), end_column: Some(end_column + 1),
            source_module: Some(module.clone()),
            target_module: Some(target.to_owned()),
            import_chain: Vec::new(),
            feature: info.as_ref().and_then(|i| i.feature.clone()),
            layer: info.as_ref().and_then(|i| i.layer.clone()),
            edge: Some(format!("{module} -> {target}")),
            expected: json!({"module_scope": true, "target": target}),
            hint: Some("Move the import to module scope. For an optional extra, declare its import roots in architecture.optional_imports and defer the load until the operation runs. Document other necessary delays at the import.".to_owned()),
            fix: None,
        });
    }
}

impl<'a> Visitor<'a> for LocalImports<'_, '_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => {
                let (local, deferred) = (self.local, self.deferred);
                self.local = true;
                self.deferred |= matches!(stmt, Stmt::FunctionDef(_));
                visitor::walk_stmt(self, stmt);
                (self.local, self.deferred) = (local, deferred);
            }
            Stmt::Import(node) if self.local => {
                for alias in &node.names {
                    let name = alias.name.as_str();
                    if !self.explained(name, None) {
                        self.report(stmt, name);
                        break;
                    }
                }
            }
            Stmt::ImportFrom(node) if self.local => {
                let base = resolve_relative(
                    &self.source.module,
                    self.source.is_package,
                    node.level,
                    node.module.as_ref().map(|name| name.as_str()),
                );
                for alias in &node.names {
                    let name = format!("{base}.{}", alias.name);
                    if !self.explained(&name, Some(&base)) {
                        self.report(stmt, &name);
                        break;
                    }
                }
            }
            _ => visitor::walk_stmt(self, stmt),
        }
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}
