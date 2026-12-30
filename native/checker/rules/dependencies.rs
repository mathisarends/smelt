//! Rules over the resolved import graph.
pub mod allowances;
mod boundaries;
mod composition;
mod contracts;
mod cycles;
mod facades;
pub(super) mod fanout;
mod members;
mod optional;
mod permissions;
mod prefixes;
mod unmatched;

pub use optional::startup_loads;
pub(super) use permissions::permits_reference;
pub use unmatched::unmatched;

use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo};
use crate::checker::analysis::facade_usage::FacadeUsage;
use crate::checker::analysis::imports::{ImportDetail, ImportIndex};
use crate::checker::analysis::mirror::Mirroring;
use crate::checker::analysis::namespace::{Namespace, project_namespaces, resolve_dotted};
use crate::checker::analysis::workspace::WorkspaceIndex;
use crate::checker::config::TestPolicy;
use crate::checker::contracts::{Contracts, ResolvedContract};
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::patterns::is_within;
use crate::checker::profile;
use crate::checker::rules::{reads_fact, shared_fact};
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::{ImportLink, Violation};
use rayon::prelude::*;
use serde_json::Value;
use std::borrow::Cow;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::sync::OnceLock;

pub const IMPORT_RULES: [&str; 15] = [
    "architecture/forbidden-layer-dependency",
    "architecture/cross-feature-import",
    "architecture/import-cycle",
    "architecture/shared-imports-feature",
    "architecture/composition-root-leak",
    "api/forbidden-module-import",
    "api/missing-facade-export",
    "architecture/member-boundary",
    "architecture/undeclared-member-dependency",
    "architecture/forbidden-importer",
    "api/forbidden-symbol-import",
    "architecture/eager-optional-import",
    "api/excess-package-import-paths",
    "complexity/excess-module-imports",
    "layout/duplicate-module-prefix",
];

/// The import rules that read the project imports of discovered tests.
pub const TEST_IMPORT_RULES: [&str; 3] = [
    "api/forbidden-module-import",
    "api/missing-facade-export",
    "api/excess-package-import-paths",
];

/// Winner and the codes it makes redundant when both report the same root cause.
const SPECIFICITY: [(&str, [&str; 2]); 2] = [
    (
        "architecture/uncovered-source",
        [
            "architecture/unknown-layer",
            "architecture/unclassified-module",
        ],
    ),
    // Shared or central code importing a feature: the feature import is the cause.
    (
        "architecture/shared-imports-feature",
        [
            "architecture/forbidden-layer-dependency",
            "architecture/composition-root-leak",
        ],
    ),
];

/// The project-wide facts the import rules read.
pub struct GraphContext<'a> {
    pub request: &'a crate::checker::config::Request,
    pub imports: &'a ImportIndex,
    pub model: &'a ArchitectureModel<'a>,
    pub files: &'a FileIndex,
    pub contracts: &'a Contracts<'a>,
    pub sources: &'a [(&'a SourceFile, &'a ParsedSource)],
    pub tests: &'a [(&'a SourceFile, &'a ParsedSource)],
    pub test_roots: &'a [String],
    pub test_policy: &'a TestPolicy,
    pub root_packages: &'a [String],
    pub canonical_exports: &'a BTreeMap<String, String>,
    pub namespaces: OnceLock<HashMap<&'a str, Namespace>>,
    pub facade_usage: OnceLock<FacadeUsage<'a>>,
    /// Compiles `tests.mirror` once for every contract and test import.
    pub mirroring: OnceLock<Mirroring<'a>>,
    /// `project.workspace: uv`.
    pub uv_workspace: bool,
    pub workspace: OnceLock<Result<WorkspaceIndex, String>>,
}

/// The rules that read each lazily built fact, which `prepare` builds first.
const NAMESPACE_RULES: [&str; 3] = [
    "api/forbidden-module-import",
    "api/excess-package-import-paths",
    "layout/duplicate-module-prefix",
];
const FACADE_USAGE_RULES: [&str; 3] = [
    "api/missing-facade-export",
    "api/forbidden-symbol-import",
    "api/excess-package-import-paths",
];
/// The rules that read the boundary imports, transitive chains included.
const BOUNDARY_RULES: [&str; 5] = [
    "architecture/forbidden-layer-dependency",
    "architecture/cross-feature-import",
    "architecture/shared-imports-feature",
    "architecture/composition-root-leak",
    "meta/unused-allowance",
];
const WORKSPACE_RULES: [&str; 2] = [
    "architecture/member-boundary",
    "architecture/undeclared-member-dependency",
];

impl<'a> GraphContext<'a> {
    /// Build the facts `rules` read, in parallel, before the rules run.
    fn prepare(&self, rules: &[&CatalogRule]) {
        rayon::join(
            || reads_fact(rules, &NAMESPACE_RULES).then(|| self.namespaces()),
            || {
                rayon::join(
                    || reads_fact(rules, &FACADE_USAGE_RULES).then(|| self.facade_usage()),
                    || reads_fact(rules, &WORKSPACE_RULES).then(|| self.workspace()),
                )
            },
        );
    }

    fn namespaces(&self) -> &HashMap<&'a str, Namespace> {
        shared_fact(&self.namespaces, || {
            project_namespaces(self.sources, &self.files.packages)
        })
    }

    fn facade_usage(&self) -> &FacadeUsage<'a> {
        shared_fact(&self.facade_usage, || {
            FacadeUsage::new(
                self.files,
                self.sources,
                self.tests,
                self.test_roots,
                self.first_party_edges(false),
            )
        })
    }

    /// The uv workspace members, or `None` outside a uv workspace.
    fn workspace(&self) -> Result<Option<&WorkspaceIndex>, String> {
        if !self.uv_workspace {
            return Ok(None);
        }
        shared_fact(&self.workspace, || WorkspaceIndex::new(self.files))
            .as_ref()
            .map(Some)
            .map_err(Clone::clone)
    }

    /// Imports between analyzed first-party modules, by importer.
    fn first_party_edges(
        &self,
        include_type_checking: bool,
    ) -> HashMap<&'a str, BTreeSet<&'a str>> {
        let mut edges: HashMap<&'a str, BTreeSet<&'a str>> = HashMap::new();
        for detail in self.imports.all_imports() {
            if detail.external || (detail.type_checking && !include_type_checking) {
                continue;
            }
            edges
                .entry(detail.importer.as_str())
                .or_default()
                .insert(detail.imported.as_str());
        }
        edges
    }

    /// Source and test callers shared by all package API policies, with their paths.
    fn package_api_imports(&self) -> impl Iterator<Item = (&'a str, &'a ImportDetail)> {
        let sources = &self.files.sources;
        self.imports
            .all_imports()
            .map(|detail| (sources[&detail.importer].path.as_str(), detail))
            .chain(
                self.imports
                    .imports_in_tests()
                    .iter()
                    .map(|(path, detail)| (path.as_str(), detail)),
            )
    }

    fn is_test_path(&self, path: &str) -> bool {
        self.files.is_test_path(path, self.test_roots)
    }

    /// Whether the import in `path` comes from inside the contracted package.
    ///
    /// Production code inside the package is. Tests are outside callers, unless the
    /// contract sets `test_access: mirrored` and the test mirrors one of its modules.
    fn inside_contract(&self, path: &str, importer: &str, contract: &ResolvedContract<'_>) -> bool {
        if !self.is_test_path(path) {
            return is_within(importer, contract.package);
        }
        contract.spec.mirrored_test_access
            && self
                .mirroring
                .get_or_init(|| Mirroring::new(self.files, self.test_policy, self.root_packages))
                .mirrored_modules(path)
                .iter()
                .any(|module| is_within(module, contract.package))
    }

    /// The module whose attribute a `from` import binds.
    ///
    /// The graph resolves `from app.billing import invoice` to the submodule
    /// `app.billing.invoice` whenever one exists. When the facade binds `invoice` to
    /// another object, as `from .invoice import invoice` does, the statement reads that
    /// attribute of `app.billing` instead.
    fn bound_module<'d>(&self, detail: &'d ImportDetail) -> &'d str {
        let Some((package, _)) = detail.imported.rsplit_once('.') else {
            return &detail.imported;
        };
        if !detail.names.contains(&detail.imported)
            || !detail.line_contents.trim_start().starts_with("from ")
        {
            return &detail.imported;
        }
        match resolve_dotted(&detail.imported, self.namespaces()) {
            Some((_, Some(_))) => package,
            _ => &detail.imported,
        }
    }
}

/// A direct import or, when enabled, a reachable dependency with its chain.
struct BoundaryImport<'a> {
    /// The import statement of the importer.
    first: &'a ImportDetail,
    /// The import that reaches the dependency, `first` itself for a direct one.
    target: &'a ImportDetail,
    chain: Vec<&'a ImportDetail>,
}

impl<'a> BoundaryImport<'a> {
    /// The importer's statement with the dependency it reaches.
    fn detail(&self) -> Cow<'a, ImportDetail> {
        if self.chain.is_empty() {
            return Cow::Borrowed(self.first);
        }
        Cow::Owned(ImportDetail {
            imported: self.target.imported.clone(),
            names: self.target.names.clone(),
            external: self.target.external,
            ..self.first.clone()
        })
    }

    /// The chain as a finding reports it.
    fn links(&self) -> Vec<ImportLink> {
        import_links(&self.chain)
    }
}

fn import_links(chain: &[&ImportDetail]) -> Vec<ImportLink> {
    chain
        .iter()
        .map(|hop| ImportLink {
            importer: hop.importer.clone(),
            imported: hop.imported.clone(),
            line: Some(hop.line),
        })
        .collect()
}

/// The parts of an import finding that differ between rules.
struct ImportFinding {
    message: String,
    expected: Value,
    hint: Option<String>,
    chain: Vec<ImportLink>,
    edge: Option<String>,
}

/// All enabled findings, in the order of `rules`.
///
/// The rules run in parallel and share the context's lazily built facts.
pub fn findings<'r>(
    rules: &[&'r CatalogRule],
    context: &GraphContext<'_>,
    scope: &str,
    enabled: impl Fn(&'r CatalogRule, &str, &str) -> bool + Sync,
) -> Result<(Vec<Violation>, Vec<allowances::Usage>), String> {
    let (boundary, ()) = rayon::join(
        || {
            if reads_fact(rules, &BOUNDARY_RULES) {
                profile::time("boundary imports", || boundary_imports(context))
            } else {
                Vec::new()
            }
        },
        || profile::time("graph facts", || context.prepare(rules)),
    );
    let per_rule: Vec<Result<Vec<Violation>, String>> = rules
        .par_iter()
        .map(|rule| rule_findings(rule, context, scope, &boundary, &enabled))
        .collect();
    let mut found = Vec::new();
    for raised in per_rule {
        found.extend(raised?);
    }
    let usage = if reads_fact(
        rules,
        &["architecture/cross-feature-import", "meta/unused-allowance"],
    ) {
        allowances::collect(context, scope, &boundary)
    } else {
        Vec::new()
    };
    Ok((found, usage))
}

fn rule_findings<'r>(
    rule: &'r CatalogRule,
    context: &GraphContext<'_>,
    scope: &str,
    boundary: &[BoundaryImport<'_>],
    enabled: &impl Fn(&'r CatalogRule, &str, &str) -> bool,
) -> Result<Vec<Violation>, String> {
    let _span = profile::span(format!("rule {}", rule.code));
    let mut found = Vec::new();
    {
        let raised = match rule.code.as_str() {
            "architecture/forbidden-importer" => {
                permissions::check_reserved_libraries(rule, context, scope)
            }
            "api/forbidden-symbol-import" => permissions::check_symbols(rule, context),
            "architecture/eager-optional-import" => optional::check(rule, context),
            "architecture/forbidden-layer-dependency" => {
                let mut findings = boundaries::check_layers(rule, context, boundary);
                findings.extend(boundaries::check_third_party(rule, context, boundary));
                findings
            }
            "architecture/cross-feature-import" => {
                boundaries::check_cross_feature(rule, context, boundary)
            }
            "architecture/import-cycle" => cycles::check(rule, context),
            "architecture/shared-imports-feature" => {
                boundaries::check_shared(rule, context, boundary)
            }
            "architecture/composition-root-leak" => {
                composition::check_composition_root(rule, context, boundary)
            }
            "api/forbidden-module-import" => contracts::check_private_modules(rule, context),
            "api/missing-facade-export" => facades::check(rule, context)?,
            "architecture/member-boundary" => members::check_boundaries(rule, context)?,
            "architecture/undeclared-member-dependency" => {
                members::check_declarations(rule, context)?
            }
            "api/excess-package-import-paths" => contracts::check_bundles(rule, context)?,
            "complexity/excess-module-imports" => fanout::check(rule, context),
            "layout/duplicate-module-prefix" => prefixes::check(rule, context),
            _ if rule.category == "project" => contracts::check_project_imports(rule, context),
            _ => Vec::new(),
        };
        for violation in raised {
            let module = violation.source_module.as_deref().unwrap_or_default();
            if enabled(rule, module, &violation.path) {
                found.push(violation);
            }
        }
    }
    Ok(found)
}

/// What the keys of the architecture in `scope` start with: a member's path or nothing.
fn policy_prefix(scope: &str) -> String {
    if scope.is_empty() {
        String::new()
    } else {
        format!("members.{scope}.")
    }
}

/// The dotted names an import binds, or the module it names.
fn imported_names(detail: &ImportDetail) -> Vec<&str> {
    if detail.names.is_empty() {
        vec![detail.imported.as_str()]
    } else {
        detail.names.iter().map(String::as_str).collect()
    }
}

fn skip_import(context: &GraphContext<'_>, detail: &ImportDetail) -> bool {
    detail.type_checking && !context.model.config.import_graph.include_type_checking
}

fn boundary_imports<'a>(context: &GraphContext<'a>) -> Vec<BoundaryImport<'a>> {
    let model = &context.model;
    // A scoped part judges only paths that start and stay inside its packages.
    let mut result: Vec<BoundaryImport<'a>> = context
        .imports
        .all_imports()
        .filter(|detail| {
            model.owns(&detail.importer) && (detail.external || model.owns(&detail.imported))
        })
        .map(|detail| BoundaryImport {
            first: detail,
            target: detail,
            chain: Vec::new(),
        })
        .collect();
    let policy = &context.model.config.import_graph;
    if !policy.transitive {
        return result;
    }
    let owned: Vec<&String> = context
        .imports
        .modules()
        .iter()
        .filter(|module| model.owns(module))
        .collect();
    let chains = |module: &&'a String| {
        let mut reached = Vec::new();
        let mut seen: HashSet<(&str, &[String])> = context
            .imports
            .imports_of(module)
            .iter()
            .filter(|detail| !skip_import(context, detail))
            .map(|detail| (detail.imported.as_str(), detail.names.as_slice()))
            .collect();
        for path in context.imports.shortest_chains_from(
            module,
            policy.include_type_checking,
            model.scope_roots(),
        ) {
            let (Some(&first), Some(&target)) = (path.first(), path.last()) else {
                continue;
            };
            let key = (target.imported.as_str(), target.names.as_slice());
            if path.len() == 1 || !seen.insert(key) {
                continue;
            }
            reached.push(BoundaryImport {
                first,
                target,
                chain: path,
            });
        }
        reached
    };
    // Modules are searched in parallel and joined in module order.
    let reached: Vec<Vec<BoundaryImport<'a>>> = owned.par_iter().map(chains).collect();
    result.extend(reached.into_iter().flatten());
    result
}

/// A feature or package initializer may export its own provider module.
fn wiring_facade(model: &ArchitectureModel<'_>, source: &ModuleInfo, target: &ModuleInfo) -> bool {
    if !target.wiring {
        return false;
    }
    let parent = target
        .name
        .rsplit_once('.')
        .map_or(target.name.as_str(), |(parent, _)| parent);
    source.name == parent
        || target.feature.as_ref().is_some_and(|feature| {
            source.feature.as_ref() == Some(feature)
                && source.name == model.feature_package_for(feature)
        })
}

fn import_violation(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    detail: &ImportDetail,
    finding: ImportFinding,
) -> Violation {
    let path = context.files.sources[&detail.importer].path.clone();
    import_violation_at(rule, context, detail, path, finding)
}

/// An import finding in `path`, which differs from the importer's for a test.
fn import_violation_at(
    rule: &CatalogRule,
    context: &GraphContext<'_>,
    detail: &ImportDetail,
    path: String,
    finding: ImportFinding,
) -> Violation {
    let info = context.model.info(&detail.importer);
    let target_module = match finding.chain.last() {
        Some(link) if rule.code != "architecture/import-cycle" => link.imported.clone(),
        _ => detail.imported.clone(),
    };
    let edge = finding.edge.unwrap_or_else(|| {
        let target = if detail.external {
            detail.top_level().to_owned()
        } else {
            context.model.node(&target_module)
        };
        format!("{} -> {target}", context.model.node(&detail.importer))
    });
    let mut expected = finding.expected;
    if finding.chain.is_empty() {
        if let Some(loader) = detail.loader {
            expected["loader"] = Value::from(loader);
        }
    } else {
        let loaders: Vec<_> = finding.chain.iter().filter_map(|hop| {
            let edge = context.imports.imports_of(&hop.importer).iter().find(|edge| {
                edge.imported == hop.imported && Some(edge.line) == hop.line
            })?;
            Some(serde_json::json!({"importer":hop.importer, "line":hop.line, "loader":edge.loader?}))
        }).collect();
        if !loaders.is_empty() {
            expected["dynamic_imports"] = Value::Array(loaders);
        }
    }
    Violation {
        code: rule.code.clone(),
        rule: rule.name.clone(),
        category: rule.category.clone(),
        message: finding.message,
        path,
        line: Some(detail.line),
        column: Some(detail.column),
        end_line: Some(detail.line),
        end_column: Some(detail.end_column),
        source_module: Some(detail.importer.clone()),
        target_module: Some(target_module),
        import_chain: finding.chain,
        feature: info.as_ref().and_then(|info| info.feature.clone()),
        layer: info.as_ref().and_then(|info| info.layer.clone()),
        edge: Some(edge),
        expected,
        hint: finding.hint,
        fix: None,
    }
}

fn join(values: &[String]) -> String {
    join_or(values, "(nothing)")
}

fn join_or(values: &[String], empty: &str) -> String {
    if values.is_empty() {
        empty.to_owned()
    } else {
        values.join(", ")
    }
}

/// Drop findings that a more specific rule already reports for the same cause.
pub fn deduplicate(violations: Vec<Violation>) -> Vec<Violation> {
    type Cause<'a> = (&'a str, Option<&'a str>, Option<usize>);
    fn key(violation: &Violation) -> Cause<'_> {
        match violation.target_module.as_deref().filter(|t| !t.is_empty()) {
            Some(target) => (&violation.path, Some(target), None),
            None => (&violation.path, None, violation.line),
        }
    }
    let redundant: Vec<bool> = {
        let mut codes: HashMap<Cause<'_>, HashSet<&str>> = HashMap::new();
        for violation in &violations {
            codes
                .entry(key(violation))
                .or_default()
                .insert(&violation.code);
        }
        violations
            .iter()
            .map(|violation| {
                let same_cause = &codes[&key(violation)];
                SPECIFICITY.iter().any(|(winner, losers)| {
                    losers.contains(&violation.code.as_str()) && same_cause.contains(winner)
                })
            })
            .collect()
    };
    violations
        .into_iter()
        .zip(redundant)
        .filter_map(|(violation, drop)| (!drop).then_some(violation))
        .collect()
}
