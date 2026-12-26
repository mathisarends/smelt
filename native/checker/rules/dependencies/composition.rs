//! The composition root can publish constructors, but project code receives dependencies.
use super::{BoundaryImport, GraphContext, ImportFinding, import_violation, skip_import};
use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo, ModuleKind};
use crate::checker::analysis::imports::{ImportDetail, type_checking_lines};
use crate::checker::analysis::installed::static_all;
use crate::checker::analysis::module_access::module_attributes;
use crate::checker::analysis::namespace::resolve_relative;
use crate::checker::analysis::walk::{TreeNode, tree_nodes};
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

struct Export<'a> {
    edge: &'a ImportDetail,
    names: Vec<String>,
}

impl Export<'_> {
    fn used_by(&self, detail: &ImportDetail, reads: &HashMap<&str, HashSet<String>>) -> bool {
        detail
            .names
            .iter()
            .any(|name| self.names.contains(name) || name.ends_with(".*"))
            || (detail.from_module.is_none()
                && reads
                    .get(detail.importer.as_str())
                    .is_some_and(|used| self.names.iter().any(|name| used.contains(name))))
    }
}

/// Inspect only modules with a plain import of a publishing facade. The
/// lexical binding resolver excludes parameters and rebound aliases.
fn qualified_reads<'a>(
    context: &GraphContext<'a>,
    exports: &HashMap<&str, Vec<Export<'_>>>,
) -> HashMap<&'a str, HashSet<String>> {
    let mut reads = HashMap::new();
    if exports.is_empty() {
        return reads;
    }
    for (source, parsed) in context.sources {
        if !context
            .imports
            .imports_of(&source.module)
            .iter()
            .any(|edge| {
                edge.from_module.is_none()
                    && exports.contains_key(edge.imported.as_str())
                    && !skip_import(context, edge)
            })
        {
            continue;
        }
        let ignored = if context.model.config.import_graph.include_type_checking {
            HashSet::new()
        } else {
            type_checking_lines(parsed)
        };
        let names = module_attributes(parsed, &source.module, source.is_package, &ignored)
            .into_iter()
            .filter(|read| exports.contains_key(read.qualified.as_str()))
            .map(|read| format!("{}.{}", read.qualified, read.node.attr))
            .collect();
        reads.insert(source.module.as_str(), names);
    }
    reads
}

/// Only a direct top-level re-export with no other reference in the package
/// qualifies. In particular a call to the factory still couples the facade to it.
fn published_roots<'a>(context: &GraphContext<'a>) -> HashMap<&'a str, Vec<Export<'a>>> {
    let mut exports = HashMap::new();
    if context.model.config.composition_root.is_empty() {
        return exports;
    }
    for (source, parsed) in context.sources {
        let package = &source.module;
        if !source.is_package
            || !context.files.found_roots.contains(package)
            || !context.model.owns(package)
        {
            continue;
        }
        let tree = parsed.module();
        let Some(mut public) = static_all(tree) else {
            continue;
        };
        for node in tree_nodes(tree) {
            if let TreeNode::Expression(Expr::Name(name)) = node {
                public.remove(name.id.as_str());
            }
        }
        for stmt in &tree.body {
            let Stmt::ImportFrom(node) = stmt else {
                continue;
            };
            let module = resolve_relative(
                package,
                true,
                node.level,
                node.module.as_ref().map(|name| name.as_str()),
            );
            if !module.starts_with(&format!("{package}."))
                || !context
                    .model
                    .info(&module)
                    .is_some_and(|target| target.kind == ModuleKind::CompositionRoot)
            {
                continue;
            }
            let line = parsed.text.line_at(usize::from(node.start()));
            let Some(edge) =
                context.imports.imports_of(package).iter().find(|detail| {
                    detail.imported == module && detail.line == line && detail.eager
                })
            else {
                continue;
            };
            let names: Vec<_> = node
                .names
                .iter()
                .map(|alias| alias.asname.as_ref().unwrap_or(&alias.name).as_str())
                .filter(|name| public.contains(*name))
                .map(|name| format!("{package}.{name}"))
                .collect();
            if names.len() == node.names.len() {
                exports
                    .entry(package.as_str())
                    .or_default()
                    .push(Export { edge, names });
            }
        }
    }
    exports
}

pub(super) fn composition_leak(
    model: &ArchitectureModel<'_>,
    source: &ModuleInfo,
    target: &ModuleInfo,
) -> bool {
    source.kind != ModuleKind::CompositionRoot
        && !source.wiring
        && (target.kind == ModuleKind::CompositionRoot || target.wiring)
        && !super::wiring_facade(model, source, target)
}

pub fn check_composition_root(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    imports: &[BoundaryImport<'_>],
) -> Vec<Violation> {
    let model = context.model;
    let mut found = Vec::new();
    let exports = published_roots(context);
    let reads = qualified_reads(context, &exports);
    // Graph reachability alone cannot tell importing one export from
    // importing a different one. Keep the chain for the actual named import.
    let mut via_facade = Vec::new();
    for item in imports.iter().filter(|item| item.chain.is_empty()) {
        if let Some(published) = exports.get(item.target.imported.as_str()) {
            for export in published
                .iter()
                .filter(|export| export.used_by(item.target, &reads))
            {
                via_facade.push(BoundaryImport {
                    first: item.first,
                    target: export.edge,
                    chain: vec![item.first, export.edge],
                });
            }
        }
    }
    let direct = imports.iter().filter(|item| {
        let Some(export) = exports
            .get(item.target.importer.as_str())
            .and_then(|entries| {
                entries
                    .iter()
                    .find(|entry| std::ptr::eq(entry.edge, item.target))
            })
        else {
            return true;
        };
        // One and two hop paths are handled above.
        item.chain.len() > 2 && export.used_by(item.chain[item.chain.len() - 2], &reads)
    });
    for item in direct.chain(&via_facade) {
        if item.target.external || skip_import(context, item.first) {
            continue;
        }
        let Some(source) = model.info(&item.first.importer) else {
            continue;
        };
        let Some(target) = model.info(&item.target.imported) else {
            continue;
        };
        if !composition_leak(model, &source, &target) {
            continue;
        }
        let label = if target.wiring {
            "wiring module"
        } else {
            "composition root"
        };
        let detail = item.detail();
        found.push(import_violation(
            rule,
            context,
            &detail,
            ImportFinding {
                message: format!(
                    "{} must not import the {label} {}",
                    detail.importer, detail.imported
                ),
                expected: json!({"composition_root": model.config.composition_root}),
                hint: Some(
                    "The composition root depends on everything; nothing depends on it. Pass \
                     what you need in from the root instead."
                        .to_owned(),
                ),
                chain: item.links(),
                edge: None,
            },
        ));
    }
    found
}
