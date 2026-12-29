//! The composition root can publish constructors, but project code receives dependencies.
use super::{BoundaryImport, GraphContext, ImportFinding, import_violation, skip_import};
use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo, ModuleKind};
use crate::checker::analysis::imports::{ImportDetail, type_checking_lines};
use crate::checker::analysis::installed::static_all;
use crate::checker::analysis::module_access::module_attributes;
use crate::checker::analysis::namespace::resolve_relative;
use crate::checker::analysis::walk::{TreeNode, tree_nodes};
use crate::checker::patterns::is_within;
use crate::checker::settings::CatalogRule;
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

type Exports<'a> = HashMap<&'a str, Vec<Export<'a>>>;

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

/// `import app.orders` binds `app`, so it reaches the facade like `import app`.
fn reaches(detail: &ImportDetail, package: &str) -> bool {
    detail.imported == package
        || (detail.from_module.is_none() && is_within(&detail.imported, package))
}

/// Inspect only modules with a plain import of a publishing facade. The
/// lexical binding resolver excludes parameters and rebound aliases.
fn qualified_reads<'a>(
    context: &GraphContext<'a>,
    exports: &Exports<'_>,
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
                    && exports.keys().any(|package| reaches(edge, package))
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
fn published_roots<'a>(context: &GraphContext<'a>) -> Exports<'a> {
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

/// Whether an indirect path crosses a published export that its importer does not use.
///
/// The facade itself only forwards the name. What the composition root imports in
/// turn is its own business, not that of the facade or of callers of other exports.
fn crosses_unused_export(
    context: &GraphContext<'_>,
    exports: &Exports<'_>,
    reads: &HashMap<&str, HashSet<String>>,
    chain: &[&ImportDetail],
) -> bool {
    let crossed = chain.iter().enumerate().find_map(|(index, hop)| {
        let export = exports
            .get(hop.importer.as_str())?
            .iter()
            .find(|export| std::ptr::eq(export.edge, *hop))?;
        Some((index, export))
    });
    let Some((index, export)) = crossed else {
        return false;
    };
    let Some(consumer) = index
        .checked_sub(1)
        .map(|previous| &chain[previous].importer)
    else {
        return true;
    };
    !context.imports.imports_of(consumer).iter().any(|edge| {
        !skip_import(context, edge)
            && reaches(edge, &export.edge.importer)
            && export.used_by(edge, reads)
    })
}

pub(super) fn composition_leak(
    model: &ArchitectureModel<'_>,
    source: &ModuleInfo,
    target: &ModuleInfo,
) -> bool {
    if model.config.feature_wiring {
        return source.kind != ModuleKind::CompositionRoot
            && (target.kind == ModuleKind::CompositionRoot
                || target.wiring && !(source.wiring && source.feature == target.feature));
    }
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
        let published = exports
            .iter()
            .filter(|(package, _)| reaches(item.target, package))
            .flat_map(|(_, published)| published);
        for export in published.filter(|export| export.used_by(item.target, &reads)) {
            via_facade.push(BoundaryImport {
                first: item.first,
                target: export.edge,
                chain: vec![item.first, export.edge],
            });
        }
    }
    let other = imports.iter().filter(|item| {
        let published = exports
            .get(item.target.importer.as_str())
            .is_some_and(|entries| {
                entries
                    .iter()
                    .any(|entry| std::ptr::eq(entry.edge, item.target))
            });
        // One and two hop paths to a published root are handled above.
        !(published && item.chain.len() <= 2)
            && !crosses_unused_export(context, &exports, &reads, &item.chain)
    });
    for item in other.chain(&via_facade) {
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
        let mut chain = item.links();
        // A plain submodule import loads the facade that the read goes through.
        for index in 1..chain.len() {
            if chain[index - 1].imported != chain[index].importer {
                chain[index - 1].imported = chain[index].importer.clone();
            }
        }
        let mut expected = json!({"composition_root": model.config.composition_root});
        let mut hint = if model.config.feature_wiring {
            "Receive the dependency from the composition module. Only that module or wiring in the same feature may register a provider.".to_owned()
        } else {
            "The composition root depends on everything; nothing depends on it. Pass \
             what you need in from the root instead."
                .to_owned()
        };
        if let Some(location) = model.config.assembly_location(&target.name) {
            expected["source"] = json!(location);
            hint.push_str(&format!(" See {location}."));
        }
        found.push(import_violation(
            rule,
            context,
            &detail,
            ImportFinding {
                message: format!(
                    "{} must not import the {label} {}",
                    detail.importer, detail.imported
                ),
                expected,
                hint: Some(hint),
                chain,
                edge: None,
            },
        ));
    }
    found
}
