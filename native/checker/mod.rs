//! The Rust analysis core. `--internal-check` serves the check engine;
//! `scripts/compare_rust_core.py` compares its findings with the Python engine's.
pub(crate) mod activation;
mod analysis;
pub(crate) mod config;
mod contracts;
mod coverage_report;
mod facade_coverage;
mod files;
mod guide;
mod meta;
pub(crate) mod patterns;
pub(crate) mod profile;
pub(crate) mod project_rules;
pub(crate) mod renames;
mod rule_policy;
mod rules;
mod settings;
pub(crate) mod snapshot;
mod source;
mod suppressions;
mod symbols;
pub(crate) mod vfs;
pub(crate) mod violation;

use analysis::architecture::{ArchitectureModel, Scope};
use analysis::facade_usage::FacadeUsage;
use analysis::imports::{ImportIndex, TestImports};
pub(crate) use analysis::installed::{await_search_path, search_path_unanswered};
use analysis::python_target::PythonTargets;
use analysis::test_syntax::{self, TestModule};
use config::Request;
use config::errors::ConfigError;
use contracts::{Contracts, FacadePolicy};
use coverage_report::ReportInputs;
use facade_coverage::{FacadeInputs, uncovered_facades, uncovered_imports};
use files::{FileIndex, SourceFile};
pub(crate) use guide::{Entry, Guide, guides};
use meta::{META_RULES, SuppressionAudit};
use patterns::{ModulePattern, PathPattern};
use rayon::prelude::*;
use regex::Regex;
use rule_policy::{
    INTERFACE_DOCSTRING, PolicyInputs, missing_rule_policies, refuse_docstring_conflict,
};
use rules::dependencies::{self, GraphContext, IMPORT_RULES, TEST_IMPORT_RULES};
use rules::structure::{self, STRUCTURE_RULES, StructureContext, TEST_READING_RULES};
use rules::testing::{self, TEST_RULES, TestProject};
use rules::{CONFIG_ONLY_RULES, TEST_SOURCE_RULES};
use serde::Deserialize;
use serde_json::{Value, json};
pub(crate) use settings::CatalogRule;
use settings::Settings;
use snapshot::Snapshot;
use source::ParsedSource;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use suppressions::Suppression;
use violation::Violation;

const CATALOG: &str = include_str!("../../smelt/rules/catalog.json");
const ANALYSIS_STACK_BYTES: usize = 256 * 1024 * 1024;
/// The strict-coverage guard, which ignores and suppressions cannot hide.
/// Meta findings about the configuration rather than a file's findings.
const CONFIGURATION_FINDINGS: [&str; 3] = [
    "meta/missing-rule-policy",
    "meta/uncovered-package-facade",
    "meta/unused-allowance",
];
const STRICT_COVERAGE: &str = "architecture/uncovered-source";
/// The rules each architecture of a uv workspace runs for its own files.
const ARCHITECTURE_SCOPED: [&str; 8] = [
    "architecture/forbidden-layer-dependency",
    "architecture/cross-feature-import",
    "architecture/import-cycle",
    "architecture/shared-imports-feature",
    "architecture/composition-root-leak",
    "architecture/unknown-layer",
    "architecture/unclassified-module",
    "meta/unused-allowance",
];
/// Rules whose findings add test-quality coverage to the report.
const TEST_QUALITY_RULES: [&str; 9] = [
    "tests/private-access",
    "tests/forbidden-mock",
    "tests/string-patch-target",
    "tests/excess-patches",
    "tests/missing-outcome-check",
    "tests/vacuous-assertion",
    "tests/unbounded-wait",
    "tests/independent-case-loop",
    "tests/missing-await-assertion",
];
/// The rule whose per-file summaries the report's ordering coverage lists.
const DEFINITION_ORDER: &str = "layout/definition-order";
/// The analysis indexes built without parsing a source.
const SYNTAX_FREE: [&str; 3] = ["files", "model", "workspace"];

/// One check run, as the Python engine requests it.
#[derive(Deserialize)]
pub struct Options {
    config: PathBuf,
    /// Rule codes the run is narrowed to; empty runs the configured rules.
    #[serde(default)]
    select: Vec<String>,
    /// Rule codes the run leaves out.
    #[serde(default)]
    ignore: Vec<String>,
    /// Enable architecture/uncovered-source for this run.
    #[serde(default)]
    strict_coverage: bool,
    /// Judge the configuration itself (meta/missing-rule-policy, meta/uncovered-package-facade); a scoped run does not.
    #[serde(default)]
    configuration_findings: bool,
    /// Check the staged Git index, whose sources and configuration replace the working tree's.
    #[serde(default)]
    index: Option<StagedIndex>,
    /// Also check this revision with the run's configuration, for the findings it already had.
    #[serde(default)]
    baseline: Option<Baseline>,
    /// The requesting interpreter's import search path, for installed packages.
    #[serde(default)]
    search_path: Option<Vec<PathBuf>>,
    /// Run the rules; without them the outcome only describes the files and coverage.
    #[serde(default = "run_rules")]
    rules: bool,
    #[serde(default)]
    document_targets: Vec<String>,
}

fn run_rules() -> bool {
    true
}

#[derive(Deserialize)]
struct StagedIndex {
    repository: PathBuf,
    /// The blob ID of each staged file, by repository-relative path.
    blobs: BTreeMap<String, String>,
}

#[derive(Deserialize)]
struct Baseline {
    repository: PathBuf,
    /// The commit to compare with.
    revision: String,
}

/// The findings of one run and what the report says about its coverage.
pub(crate) struct Outcome {
    pub(crate) violations: Vec<Value>,
    pub(crate) suppressed: usize,
    /// The findings YAML `ignore` entries hid.
    pub(crate) ignored: usize,
    /// Configuration warnings only a complete check can judge, each with its key,
    /// source and message.
    pub(crate) configuration_warnings: Vec<Value>,
    pub(crate) coverage: Value,
    pub(crate) modules: usize,
    pub(crate) paths: Vec<String>,
    /// The SHA-256 of each text a fixable finding was found in, by path.
    digests: BTreeMap<String, String>,
    /// The baseline revision's findings, each with the text of its line.
    pub(crate) baseline: Option<Vec<Value>>,
    /// Whether the project held no file a rule checks.
    empty: bool,
    /// The sources, packages and tests the check discovered.
    pub(crate) files: Value,
    /// Each `architecture.canonical_exports` declaration that failed, with why.
    pub(crate) ownership_issues: Vec<(String, String)>,
    /// The features each architecture found, by workspace member; "" is the root.
    pub(crate) features: Vec<(String, Vec<String>)>,
}

/// The revision a native check compares its findings with.
pub(crate) struct Compared<'a> {
    pub(crate) repository: PathBuf,
    pub(crate) revision: String,
    /// The repository's top level as the check's configuration sees it.
    pub(crate) top: PathBuf,
    /// The blob ID of each file a staged check mounts, by repository-relative path.
    pub(crate) index: Option<&'a BTreeMap<String, String>>,
}

/// Check the working tree under a configuration the caller loaded, for the
/// native `smelt check`; `None` for any failure the Python CLI reports instead.
pub(crate) fn check_loaded(
    loaded: &config::load::LoadedConfig,
    select: Vec<String>,
    ignore: &[String],
    strict_coverage: bool,
    configuration_findings: bool,
    baseline: Option<Compared>,
) -> Option<Outcome> {
    let load = || {
        let mut request = Request::from_loaded(loaded, select.clone())?;
        if strict_coverage {
            request.force_strict_coverage()?;
        }
        Ok::<_, String>(request)
    };
    let request = load().ok()?;
    let Some(compared) = baseline else {
        return check(&request, ignore, configuration_findings, true).ok();
    };
    let top = compared.top;
    let baseline = Baseline {
        repository: compared.repository,
        revision: compared.revision,
    };
    // The base revision judges no configuration, so only such a check equals it.
    let index = compared.index.filter(|_| !configuration_findings);
    // The base revision is checked while the run's own check proceeds.
    std::thread::scope(|scope| {
        let before = std::thread::Builder::new()
            .name("baseline".to_owned())
            .stack_size(ANALYSIS_STACK_BYTES)
            .spawn_scoped(scope, || {
                baseline_findings(&baseline, &top, index, ignore, || {
                    load().map_err(Failure::from)
                })
            })
            .ok()?;
        let outcome = check(&request, ignore, configuration_findings, true);
        let findings = before.join().ok()?.ok()?;
        let mut outcome = outcome.ok()?;
        outcome.baseline = Some(findings.unwrap_or_else(|| outcome.as_baseline(&request.root)));
        Some(outcome)
    })
}

/// Run the check that stdin requests as JSON `Options` and print its outcome.
///
/// An error prints `{"error": message}` and exits 2, so the engine can raise it.
pub fn serve_check() -> i32 {
    profile::start();
    let code = respond_to_check();
    profile::report();
    code
}

fn respond_to_check() -> i32 {
    let mut input = String::new();
    let outcome = profile::time("check request", || {
        io::stdin()
            .read_to_string(&mut input)
            .map_err(|error| error.to_string())
            .and_then(|_| {
                serde_json::from_str::<Options>(&input).map_err(|error| error.to_string())
            })
            .map_err(Failure::Message)
            .and_then(run)
    });
    let _span = profile::span("write outcome");
    let (output, code) = match outcome {
        Ok(outcome) => (
            json!({
                "violations": outcome.violations,
                "suppressed": outcome.suppressed,
                "ignored": outcome.ignored,
                "configuration_warnings": outcome.configuration_warnings,
                "coverage": outcome.coverage,
                "modules": outcome.modules,
                "paths": outcome.paths,
                "digests": outcome.digests,
                "baseline": outcome.baseline,
                "files": outcome.files,
                "ownership_issues": outcome.ownership_issues,
            }),
            0,
        ),
        Err(Failure::Message(message)) => (json!({"error": message}), 2),
        Err(Failure::Config(error)) => (
            json!({
                "error": error.render(),
                "config": {
                    "source": error.source,
                    "issues": error.issues.iter().map(|issue| json!({
                        "path": issue.path,
                        "message": issue.message,
                        "source": issue.source,
                    })).collect::<Vec<_>>(),
                },
            }),
            2,
        ),
    };
    match write_output(&output.to_string()) {
        Ok(()) => code,
        Err(message) => {
            eprintln!("smelt core: {message}");
            2
        }
    }
}

/// The project settings discovery reads, as the engine sends them.
#[derive(Deserialize)]
struct FilesRequest {
    root: PathBuf,
    root_packages: Vec<String>,
    source_roots: Vec<String>,
    test_roots: Vec<String>,
    exclude: Vec<String>,
    /// Whether a file naming policy reads YAML files.
    yaml: bool,
    /// Whether an instruction budget reads the agent instruction files.
    #[serde(default)]
    instructions: bool,
    #[serde(default)]
    document_budgets: std::collections::BTreeMap<String, u64>,
    /// Also report the imports between uv workspace members, as `member_edges`.
    #[serde(default)]
    member_edges: bool,
    #[serde(default)]
    import_roots: bool,
}

/// Discover the files of the project stdin describes and print the inventory.
///
/// An error prints `{"error": message}` and exits 2, as a check does.
pub fn serve_files() -> i32 {
    let mut input = String::new();
    let inventory = io::stdin()
        .read_to_string(&mut input)
        .map_err(|error| error.to_string())
        .and_then(|_| {
            serde_json::from_str::<FilesRequest>(&input).map_err(|error| error.to_string())
        })
        .and_then(|request| {
            let project = config::Project {
                instructions: request.instructions,
                markdown: Vec::new(),
                document_budgets: request.document_budgets,
                root_packages: request.root_packages,
                source_roots: request.source_roots,
                test_roots: request.test_roots,
                exclude: request.exclude,
                exclusions: Vec::new(),
                python_version: None,
                uv_workspace: false,
                workspace_layout: None,
            };
            let files = FileIndex::scan(&request.root, &project)?;
            let mut inventory = files.inventory(request.yaml);
            if request.member_edges {
                inventory["member_edges"] = json!(member_edges(&files, &project.root_packages)?);
            }
            if request.import_roots {
                let sources: Vec<_> = files.sources.values().collect();
                let tests: Vec<_> = files.tests.values().chain(files.test_support.values()).collect();
                inventory["import_roots"] = with_analysis_pool(|| -> Result<Value, String> {
                    Ok(json!({
                        "source": ImportIndex::external_roots(&files, &project.root_packages, &sources)?,
                        "test": ImportIndex::external_roots(&files, &project.root_packages, &tests)?,
                    }))
                })??;
            }
            Ok(inventory)
        });
    let (output, code) = match inventory {
        Ok(inventory) => (inventory, 0),
        Err(message) => (json!({"error": message}), 2),
    };
    match write_output(&output.to_string()) {
        Ok(()) => code,
        Err(message) => {
            eprintln!("smelt core: {message}");
            2
        }
    }
}

/// The imports between the uv workspace members of `files`.
fn member_edges(files: &FileIndex, roots: &[String]) -> Result<Vec<(String, String)>, String> {
    let sources: Vec<&SourceFile> = files.sources.values().collect();
    with_analysis_pool(|| {
        let parsed = parse_sources(&sources, true)?;
        let pairs: Vec<(&SourceFile, &ParsedSource)> =
            sources.iter().copied().zip(&parsed).collect();
        let imports = ImportIndex::build(files, roots, &pairs, &[])?;
        analysis::workspace::member_edges(files, &imports)
    })?
}

/// Print the symbols of the modules stdin lists, for `smelt init` to trace.
///
/// An error prints `{"error": message}` and exits 2, as a check does.
pub fn serve_symbols() -> i32 {
    let mut input = String::new();
    let report = io::stdin()
        .read_to_string(&mut input)
        .map_err(|error| error.to_string())
        .and_then(|_| {
            serde_json::from_str::<symbols::SymbolsRequest>(&input)
                .map_err(|error| error.to_string())
        })
        .and_then(|request| with_analysis_pool(|| symbols::symbols(&request)));
    let (output, code) = match report {
        Ok(found) => (json!({"symbols": found}), 0),
        Err(message) => (json!({"error": message}), 2),
    };
    match write_output(&output.to_string()) {
        Ok(()) => code,
        Err(message) => {
            eprintln!("smelt core: {message}");
            2
        }
    }
}

pub fn serve_project_rules() -> i32 {
    let output = project_rules::metadata().unwrap_or_else(|error| json!({"error": error}));
    if write_output(&output.to_string()).is_err() {
        2
    } else {
        0
    }
}

pub(crate) fn catalog(plans: &[project_rules::Plan]) -> Result<Vec<CatalogRule>, String> {
    let mut rules: Vec<CatalogRule> =
        serde_json::from_str(CATALOG).map_err(|error| error.to_string())?;
    rules.extend(plans.iter().map(CatalogRule::from));
    rules.sort_by(|left, right| left.code.cmp(&right.code));
    Ok(rules)
}

/// Load one configuration and print it, or its error, as JSON.
pub fn serve_config(path: &Path) -> i32 {
    let description = match config::load::load_config(path) {
        Ok(loaded) => config::load::describe(&loaded),
        Err(error) => json!({"ok": false, "error": error.render()}),
    };
    match write_output(&description.to_string()) {
        Ok(()) => 0,
        Err(message) => {
            eprintln!("smelt core: {message}");
            2
        }
    }
}

fn write_output(output: &str) -> Result<(), String> {
    let mut stdout = io::stdout().lock();
    stdout
        .write_all(output.as_bytes())
        .and_then(|()| stdout.flush())
        .map_err(|error| error.to_string())
}

/// Why a check failed.
enum Failure {
    /// A configuration the user must fix, reported with its issues.
    Config(ConfigError),
    Message(String),
}

impl From<String> for Failure {
    fn from(message: String) -> Self {
        Self::Message(message)
    }
}

fn run(options: Options) -> Result<Outcome, Failure> {
    if let Some(entries) = &options.search_path {
        analysis::installed::use_search_path(entries.clone());
    }
    let index = profile::time("mount staged index", || {
        options
            .index
            .as_ref()
            .map(|staged| Snapshot::index(&staged.repository, &staged.blobs))
            .transpose()
    })?;
    let config = match (&index, &options.index) {
        (Some(snapshot), Some(staged)) => snapshot.locate(&staged.repository, &options.config)?,
        _ => options.config.clone(),
    };
    let load = || {
        let _span = profile::span("load configuration");
        let mut request = Request::load(&config, options.select.clone())?;
        if options.strict_coverage {
            request.force_strict_coverage()?;
        }
        Ok::<_, String>(request)
    };
    let mut request = load()?;
    request.document_targets = options.document_targets;
    let top = index.as_ref().map(Snapshot::tree).or(options
        .baseline
        .as_ref()
        .map(|baseline| baseline.repository.as_path()));
    // The base revision is judged with every rule, without configuration
    // findings or document targets, so only such a check equals it.
    let staged = options
        .index
        .as_ref()
        .map(|staged| &staged.blobs)
        .filter(|_| {
            options.rules && !options.configuration_findings && request.document_targets.is_empty()
        });
    // The base revision is written and checked while the run's own check proceeds.
    std::thread::scope(|scope| {
        let before = options
            .baseline
            .as_ref()
            .zip(top)
            .map(|(baseline, top)| {
                std::thread::Builder::new()
                    // The analysis pool and the profile name their threads after it.
                    .name("baseline".to_owned())
                    .stack_size(ANALYSIS_STACK_BYTES)
                    .spawn_scoped(scope, || {
                        baseline_findings(baseline, top, staged, &options.ignore, || {
                            load().map_err(Failure::from)
                        })
                    })
                    .map_err(|error| Failure::from(error.to_string()))
            })
            .transpose()?;
        let mut outcome = check(
            &request,
            &options.ignore,
            options.configuration_findings,
            options.rules,
        )?;
        if let Some(before) = before {
            let findings = before
                .join()
                .map_err(|_| Failure::from("the baseline check panicked".to_owned()))??;
            outcome.baseline = Some(findings.unwrap_or_else(|| outcome.as_baseline(&request.root)));
        }
        Ok(outcome)
    })
}

impl Outcome {
    /// What `baseline_findings` reports for a revision that mounts this
    /// check's files: these findings, and none for a project without files.
    fn as_baseline(&self, root: &Path) -> Vec<Value> {
        if self.empty {
            return Vec::new();
        }
        with_lines(root, self.violations.clone())
    }
}

/// The findings `baseline` already had, judged by the loaded request, with
/// their lines; `None` when it mounts the files of the staged `index`, whose
/// check then makes the same findings.
///
/// `top` is the repository's top level as the request sees it.
fn baseline_findings(
    baseline: &Baseline,
    top: &Path,
    index: Option<&BTreeMap<String, String>>,
    ignore: &[String],
    load: impl FnOnce() -> Result<Request, Failure>,
) -> Result<Option<Vec<Value>>, Failure> {
    let Some(snapshot) = profile::time("mount base revision", || {
        Snapshot::revision(&baseline.repository, &baseline.revision, index)
    })?
    else {
        return Ok(None);
    };
    let mut request = load()?;
    let root = snapshot.locate(top, &request.root)?;
    // A project the revision lacks, or one without files, had no findings.
    if !vfs::is_dir(&root) {
        return Ok(Some(Vec::new()));
    }
    request.root = root;
    let findings = with_files(&request, |files| {
        if holds_nothing(&request, &files) {
            return Ok(Vec::new());
        }
        Ok(check_files(&request, files, ignore, false, true)?.violations)
    })?;
    Ok(Some(with_lines(&request.root, findings)))
}

/// Whether the project of `request` has no file a rule checks.
fn holds_nothing(request: &Request, files: &FileIndex) -> bool {
    files.sources.is_empty()
        && files.tests.is_empty()
        && files.test_support.is_empty()
        && (!request.file_naming.checks_yaml() || files.yaml_paths().is_empty())
        && files.document_paths().is_empty()
}

/// Each finding with the text of its line, as the Python engine fingerprints it.
fn with_lines(root: &Path, violations: Vec<Value>) -> Vec<Value> {
    let mut texts: HashMap<String, Vec<String>> = HashMap::new();
    violations
        .into_iter()
        .map(|mut violation| {
            let path = violation["path"].as_str().unwrap_or_default().to_owned();
            let line = violation["line"].as_u64().unwrap_or(0) as usize;
            let text = if path.is_empty() || line == 0 {
                String::new()
            } else {
                let lines = texts
                    .entry(path.clone())
                    .or_insert_with(|| python_lines(&root.join(&path)));
                lines.get(line - 1).cloned().unwrap_or_default()
            };
            violation["snippet"] = json!(text);
            violation
        })
        .collect()
}

/// The lines of a text file as Python's `str.splitlines` splits them.
fn python_lines(path: &Path) -> Vec<String> {
    let Ok(text) = config::paths::read_text(path) else {
        return Vec::new();
    };
    let text = text.strip_prefix('\u{feff}').unwrap_or(&text);
    let mut lines: Vec<String> = text
        .split([
            '\n', '\u{b}', '\u{c}', '\u{1c}', '\u{1d}', '\u{1e}', '\u{85}', '\u{2028}', '\u{2029}',
        ])
        .map(str::to_owned)
        .collect();
    if lines.last().is_some_and(String::is_empty) {
        lines.pop();
    }
    lines
}

/// Check the project `request` describes, leaving out the `ignore` rules, or
/// without rules only describe its files and coverage.
///
/// The whole check runs on an analysis pool, so discovery lists directories in
/// parallel too, and every walk of the check shares their listings.
fn check(
    request: &Request,
    ignore: &[String],
    configuration_findings: bool,
    with_rules: bool,
) -> Result<Outcome, Failure> {
    with_files(request, |files| {
        check_files(request, files, ignore, configuration_findings, with_rules)
    })
}

/// Discover files once per snapshot and share directory listings through analysis.
fn with_files<R: Send>(
    request: &Request,
    work: impl FnOnce(FileIndex) -> Result<R, Failure> + Send,
) -> Result<R, Failure> {
    let _listings = vfs::ListingCache::enable();
    with_analysis_pool(|| {
        let files = profile::time("discover files", || FileIndex::discover(request))?;
        work(files)
    })?
}

/// The architecture of the project, or of a workspace as its scoped architectures.
fn architecture_model<'a>(request: &'a Request, files: &'a FileIndex) -> ArchitectureModel<'a> {
    let roots = &request.project.root_packages;
    if request.workspace_packages.is_empty() {
        return ArchitectureModel::build(&request.architecture, roots, files, Scope::Project);
    }
    let root_packages = request
        .workspace_packages
        .get("")
        .map_or(&[][..], Vec::as_slice);
    // Python's order: the root part first, then the members by path.
    let parts: Vec<ArchitectureModel<'_>> = request
        .workspace_packages
        .iter()
        .filter_map(|(scope, packages)| {
            let architecture = if scope.is_empty() {
                Some(&request.architecture)
            } else {
                request.member_architectures.get(scope)
            }?;
            Some(ArchitectureModel::build(
                architecture,
                roots,
                files,
                Scope::Part(packages),
            ))
        })
        .collect();
    ArchitectureModel::combine(&request.architecture, roots, files, root_packages, parts)
}

/// The features each architecture found, by workspace member; "" is the root.
fn feature_names(request: &Request, model: &ArchitectureModel<'_>) -> Vec<(String, Vec<String>)> {
    let names = |model: &ArchitectureModel<'_>| model.feature_names().map(str::to_owned).collect();
    if model.parts().is_empty() {
        return vec![(String::new(), names(model))];
    }
    request
        .workspace_packages
        .keys()
        .cloned()
        .zip(model.parts().iter().map(names))
        .collect()
}

fn check_files(
    request: &Request,
    mut files: FileIndex,
    ignore: &[String],
    configuration_findings: bool,
    with_rules: bool,
) -> Result<Outcome, Failure> {
    let empty = holds_nothing(request, &files);
    let catalog = catalog(&request.plans)?;
    let settings = Settings::new(&catalog, request);
    let ignored = |rule: &&CatalogRule| !with_rules || ignore.contains(&rule.code);
    // The meta rules judge the run after filtering instead of checking sources.
    let (meta_rules, active): (Vec<&CatalogRule>, Vec<&CatalogRule>) = settings
        .active(&request.select)
        .into_iter()
        .filter(|rule| !ignored(rule))
        .partition(|rule| META_RULES.contains(&rule.code.as_str()));
    // The rules a full run with this configuration executes, as meta/missing-rule-policy and meta/uncovered-package-facade judge it.
    let configured: HashSet<&str> = settings
        .active(&[])
        .into_iter()
        .filter(|rule| !ignored(rule))
        .map(|rule| rule.code.as_str())
        .collect();
    let find_active = |code: &str| active.iter().find(|rule| rule.code == code);
    if find_active("docs/missing-document-budget").is_some()
        || find_active("docs/excess-paragraph-words").is_some()
    {
        files.include_markdown();
    }
    let contracts = profile::time("resolve contracts", || Contracts::resolve(request, &files))?;
    // Conflicting facade thresholds are a configuration error, not a failed rule.
    for (code, policy) in [
        ("api/missing-facade-export", FacadePolicy::Export),
        ("api/excess-package-import-paths", FacadePolicy::Bundle),
    ] {
        if active.iter().any(|rule| rule.code == code) {
            contracts.facade_policies(policy).map_err(Failure::Config)?;
        }
    }
    if let Some(required) = find_active(INTERFACE_DOCSTRING)
        && find_active("layout/forbidden-docstring").is_some()
    {
        refuse_docstring_conflict(required, &settings, &contracts, &files)
            .map_err(Failure::Config)?;
    }
    let report_ordering = active.iter().any(|rule| rule.code == DEFINITION_ORDER);
    let report_test_quality = active
        .iter()
        .any(|rule| TEST_QUALITY_RULES.contains(&rule.code.as_str()));
    let ignores = Ignores::new(request, &settings)?;
    let names: HashMap<&str, &str> = catalog
        .iter()
        .map(|rule| (rule.name.as_str(), rule.code.as_str()))
        .collect();
    let meta_rule = |code: &str| {
        meta_rules
            .iter()
            .copied()
            .find(|rule| rule.code == code)
            .map(|rule| (rule, settings.active_severity(rule)))
    };
    let audit = SuppressionAudit {
        unused: meta_rule("meta/unused-suppression"),
        reason: meta_rule("meta/missing-suppression-reason"),
        // The rules a full run would execute; the others are off and need no suppression.
        enabled: settings
            .active(&[])
            .into_iter()
            .map(|rule| rule.code.as_str())
            .filter(|code| !META_RULES.contains(code))
            .collect(),
        checked: active.iter().map(|rule| rule.code.as_str()).collect(),
        names: &names,
    };
    let targets = PythonTargets::new(
        &files.root,
        &request.project.source_roots,
        request.project.python_version.as_deref(),
    );
    let (test_rules, other_rules): (Vec<&CatalogRule>, Vec<&CatalogRule>) = active
        .iter()
        .copied()
        .partition(|rule| TEST_RULES.contains(&rule.code.as_str()));
    let (mut import_rules, other_rules): (Vec<&CatalogRule>, Vec<&CatalogRule>) = other_rules
        .into_iter()
        .partition(|rule| IMPORT_RULES.contains(&rule.code.as_str()));
    // meta/unused-allowance consumes graph evidence even when selected on its own. Its
    // decision waits for the full coverage inventory, like other meta rules.
    if let Some((rule, _)) = meta_rule("meta/unused-allowance") {
        import_rules.push(rule);
    }
    let (structure_rules, file_rules): (Vec<&CatalogRule>, Vec<&CatalogRule>) = other_rules
        .into_iter()
        .partition(|rule| STRUCTURE_RULES.contains(&rule.code.as_str()));
    let (project_rules, file_rules): (Vec<_>, Vec<_>) = file_rules
        .into_iter()
        .partition(|rule| rule.category == "project");
    let plans: Vec<_> = project_rules
        .into_iter()
        .filter_map(|rule| {
            request
                .plans
                .iter()
                .find(|plan| plan.code == rule.code)
                .map(|plan| (rule, plan))
        })
        .collect();
    let analysis = Analysis {
        active: &file_rules,
        project: rules::Project {
            contracts: &contracts,
            targets: &targets,
            roots: &request.project.root_packages,
        },
        settings: &settings,
        selected: !request.select.is_empty(),
    };
    let sources: Vec<&SourceFile> = files.sources.values().collect();
    let quality_exclude = path_patterns(&request.tests.quality_exclude)?;
    let forbidden_mocks = path_patterns(&request.tests.forbidden_mock_paths)?;
    let all_tests: Vec<&SourceFile> = files.tests.values().collect();
    let test_support: Vec<&SourceFile> = files.test_support.values().collect();
    let members = if request.project.uv_workspace {
        Some(analysis::workspace::member_paths(&files)?)
    } else {
        None
    };
    let known: HashSet<&str> = files
        .sources
        .keys()
        .chain(&files.packages)
        .map(String::as_str)
        .collect();
    let test_namespaces: HashSet<String> = all_tests
        .iter()
        .chain(&test_support)
        .flat_map(|test| {
            let parts: Vec<&str> = test.module.split('.').collect();
            (1..=parts.len())
                .map(|end| parts[..end].join("."))
                .collect::<Vec<_>>()
        })
        .filter(|name| !known.contains(name.as_str()))
        .collect();
    let test_project = TestProject {
        policy: &request.tests,
        imports: find_active("tests/forbidden-test-import")
            .map(|_| TestImports::new(&files, &known)),
        known: &known,
        test_namespaces: &test_namespaces,
        forbidden_mocks: &forbidden_mocks,
        mock_ban: test_rules
            .iter()
            .copied()
            .find(|rule| rule.code == "tests/forbidden-mock"),
        tracked_skip_reason: test_rules
            .iter()
            .any(|rule| rule.code == "tests/missing-skip-reason")
            .then(|| Regex::new(&request.tests.skip_reason_pattern))
            .transpose()
            .map_err(|error| error.to_string())?,
    };
    // A source that does not parse stops the check only when a rule reads syntax.
    let needs_syntax = meta_rule("meta/unused-allowance").is_some()
        || active.iter().any(|rule| {
            rule.requires
                .iter()
                .any(|index| !SYNTAX_FREE.contains(&index.as_str()))
        })
        || (configuration_findings
            && meta_rule("meta/uncovered-package-facade").is_some()
            && configured.contains("api/prefer-facade-import"));
    let mut ownership_issues = Vec::new();
    let (mut violations, suppressed, ignored, warnings, coverage, digests, features) = (|| {
        let parsed = profile::time("parse sources", || parse_sources(&sources, needs_syntax))?;
        let source_pairs: Vec<(&SourceFile, &ParsedSource)> =
            sources.iter().copied().zip(&parsed).collect();
        // Ownership declarations are verified against the static exports of the sources.
        if !request.canonical_exports.is_empty() {
            let usage = FacadeUsage::new(
                &files,
                &source_pairs,
                &[],
                &request.project.test_roots,
                HashMap::new(),
            );
            ownership_issues = usage.canonical_exports(&request.canonical_exports).1;
        }
        let imports_tests = rules::reads_fact(&import_rules, &TEST_IMPORT_RULES);
        let test_source_rules: Vec<&CatalogRule> = file_rules
            .iter()
            .copied()
            .filter(|rule| TEST_SOURCE_RULES.contains(&rule.code.as_str()))
            .collect();
        let checks_test_sources = !test_source_rules.is_empty()
            || rules::reads_fact(&structure_rules, &structure::TEST_SOURCE_RULES);
        let reads_tests = checks_test_sources
            || imports_tests
            || !test_rules.is_empty()
            || rules::reads_fact(&structure_rules, &TEST_READING_RULES);
        let parsed_tests = if reads_tests {
            profile::time("parse tests", || parse_all(&all_tests))?
        } else {
            Vec::new()
        };
        let all_test_pairs: Vec<(&SourceFile, &ParsedSource)> =
            all_tests.iter().copied().zip(&parsed_tests).collect();
        let parsed_support = if checks_test_sources || imports_tests {
            profile::time("parse test support", || {
                test_support
                    .par_iter()
                    .map(|&file| ParsedSource::read(file).map(|parsed| (file, parsed)))
                    // Import-only scans have always skipped unreadable helpers.
                    .filter(|result| checks_test_sources || result.is_ok())
                    .collect::<Result<Vec<_>, _>>()
            })?
        } else {
            Vec::new()
        };
        let test_sources: Vec<_> = all_test_pairs
            .iter()
            .copied()
            .chain(parsed_support.iter().map(|(file, parsed)| (*file, parsed)))
            .collect();
        let mut outcomes: Vec<Vec<Violation>> =
            profile::time("file rules", || {
                let mut outcomes: Vec<Vec<Violation>> = source_pairs
                    .par_iter()
                    .map(|(source, parsed)| analysis.file(source, parsed))
                    .collect();
                if !test_source_rules.is_empty() {
                    outcomes.par_extend(test_sources.par_iter().map(|(test, parsed)| {
                        analysis.test_source(&test_source_rules, test, parsed)
                    }));
                }
                outcomes
            });
        let shared_coverage = OnceLock::new();
        let model_span = profile::span("architecture model");
        let model = architecture_model(request, &files);
        drop(model_span);
        if !plans.is_empty() {
            outcomes.par_extend(source_pairs.par_iter().map(|(source, parsed)| {
                let info = model.info(&source.module);
                let layer = info.as_ref().and_then(|info| info.layer.as_deref());
                project_rules::check(&plans, source, parsed, layer, &files, &analysis)
            }));
        }
        let features = feature_names(request, &model);
        let mut usage = Vec::new();
        let mut unresolved = Vec::new();
        // Internal: what each optional-import entry loads, for `smelt context`.
        let mut startup = Vec::new();
        let mut warnings = Vec::new();
        if configuration_findings && find_active("docs/excess-document-words").is_some() {
            warnings.extend(structure::unmatched_budgets(request, &files));
        }
        if !import_rules.is_empty() || !structure_rules.is_empty() {
            let imports = if import_rules.is_empty() {
                None
            } else {
                Some(profile::time("import index", || {
                    ImportIndex::build(
                        &files,
                        &request.project.root_packages,
                        &source_pairs,
                        if imports_tests { &test_sources } else { &[] },
                    )
                })?)
            };
            if configuration_findings
                && structure_rules
                    .iter()
                    .any(|rule| rule.code == "visibility/prefer-private-symbol")
            {
                warnings.extend(structure::stale_public_symbols(
                    request,
                    &contracts,
                    &files,
                    &source_pairs,
                ));
            }
            if let Some(index) = &imports {
                unresolved.extend(index.unresolved().cloned());
                startup.extend(dependencies::startup_loads(
                    &request.architecture.optional_imports,
                    index,
                ));
                if configuration_findings {
                    let active = |code: &str| import_rules.iter().any(|rule| rule.code == code);
                    warnings.extend(dependencies::unmatched(
                        request,
                        &files,
                        index,
                        active("architecture/forbidden-importer"),
                        active("architecture/eager-optional-import"),
                    ));
                }
            }
            // The findings of one architecture and the allowances its imports used.
            let graph = |scope: &str,
                         import_rules: &[&CatalogRule],
                         structure_rules: &[&CatalogRule],
                         model: &ArchitectureModel<'_>|
             -> Result<(Vec<Violation>, Vec<_>), String> {
                let severity = |rule, module: &str, path: &str| {
                    settings.severity(rule, &contracts, module, path, analysis.selected)
                };
                // Graph and structure rules share no lazily built facts, so they run together.
                let graph_findings = || {
                    let Some(imports) = imports.as_ref().filter(|_| !import_rules.is_empty())
                    else {
                        return Ok((Vec::new(), Vec::new()));
                    };
                    let context = GraphContext {
                        request,
                        imports,
                        model,
                        files: &files,
                        contracts: &contracts,
                        sources: &source_pairs,
                        tests: &all_test_pairs,
                        test_roots: &request.project.test_roots,
                        test_policy: &request.tests,
                        root_packages: &request.project.root_packages,
                        canonical_exports: &request.canonical_exports,
                        namespaces: OnceLock::new(),
                        facade_usage: OnceLock::new(),
                        mirroring: OnceLock::new(),
                        uv_workspace: request.project.uv_workspace,
                        workspace: OnceLock::new(),
                    };
                    dependencies::findings(import_rules, &context, scope, severity)
                };
                let structure_findings = || {
                    if structure_rules.is_empty() {
                        return Ok(Vec::new());
                    }
                    let context = StructureContext {
                        files: &files,
                        model,
                        contracts: &contracts,
                        sources: &source_pairs,
                        tests: &all_test_pairs,
                        test_sources: &test_sources,
                        test_roots: &request.project.test_roots,
                        forbidden_names: &request.forbidden_names,
                        file_naming: &request.file_naming,
                        max_instruction_words: request.max_instruction_words,
                        max_paragraph_words: request.max_paragraph_words,
                        project: &request.project,
                        targets: &targets,
                        test_policy: &request.tests,
                        strict_coverage: request.strict_coverage,
                        coverage: &shared_coverage,
                        quality_exclude: &quality_exclude,
                        member_usage: OnceLock::new(),
                        test_modules: OnceLock::new(),
                        definitions: OnceLock::new(),
                    };
                    structure::findings(structure_rules, &context, severity)
                };
                let (graph, structure) = rayon::join(graph_findings, structure_findings);
                let (mut found, allowances) = graph?;
                found.extend(structure?);
                Ok((found, allowances))
            };
            let mut found = Vec::new();
            if request.workspace_packages.is_empty() {
                let (violations, allowances) = graph("", &import_rules, &structure_rules, &model)?;
                found.extend(violations);
                usage.extend(allowances);
            } else {
                // Every architecture of a uv workspace judges only its own files.
                let scoped =
                    |rule: &&CatalogRule| ARCHITECTURE_SCOPED.contains(&rule.code.as_str());
                let (scoped_imports, shared_imports): (Vec<&CatalogRule>, Vec<&CatalogRule>) =
                    import_rules.iter().copied().partition(scoped);
                let (scoped_structure, shared_structure): (Vec<&CatalogRule>, Vec<&CatalogRule>) =
                    structure_rules.iter().copied().partition(scoped);
                let (violations, allowances) =
                    graph("", &shared_imports, &shared_structure, &model)?;
                found.extend(violations);
                usage.extend(allowances);
                if !scoped_imports.is_empty() || !scoped_structure.is_empty() {
                    let members: Vec<&str> = request
                        .workspace_packages
                        .keys()
                        .map(String::as_str)
                        .filter(|path| !path.is_empty())
                        .collect();
                    let owner = |path: &str| {
                        members
                            .iter()
                            .copied()
                            .filter(|member| {
                                path == *member
                                    || path
                                        .strip_prefix(member)
                                        .is_some_and(|rest| rest.starts_with('/'))
                            })
                            .max_by_key(|member| member.len())
                            .unwrap_or("")
                    };
                    // Members are judged in parallel and joined in member order.
                    let scopes: Vec<(&String, &ArchitectureModel<'_>)> = request
                        .workspace_packages
                        .keys()
                        .zip(model.parts())
                        .collect();
                    let judged: Vec<Result<(Vec<Violation>, Vec<_>), String>> = scopes
                        .par_iter()
                        .map(|(scope, part)| graph(scope, &scoped_imports, &scoped_structure, part))
                        .collect();
                    for ((scope, _), judged) in scopes.iter().zip(judged) {
                        let (violations, allowances) = judged?;
                        usage.extend(allowances);
                        found.extend(
                            violations
                                .into_iter()
                                .filter(|violation| owner(&violation.path) == *scope),
                        );
                    }
                }
            }
            outcomes.push(found);
        }
        // Test-quality exclusions only exempt tests from the test rules.
        let test_pairs: Vec<(&SourceFile, &ParsedSource)> = all_test_pairs
            .iter()
            .copied()
            .filter(|(test, _)| !quality_exclude.iter().any(|item| item.matches(&test.path)))
            .collect();
        if let Some(rule) = test_rules
            .iter()
            .find(|rule| rule.code == "tests/duplicate-test-double")
        {
            outcomes.push(testing::doubles::duplicate_doubles(
                rule,
                &source_pairs,
                &test_pairs,
                members.as_deref().unwrap_or_default(),
                request.tests.duplicate_test_double_min_modules,
                |path| settings.severity(rule, &contracts, "", path, analysis.selected),
            ));
        }
        if let Some(rule) = test_rules
            .iter()
            .find(|rule| rule.code == "tests/fixture-shadowing")
        {
            outcomes.push(rules::integrations::pytest::fixtures::fixture_shadows(
                rule,
                &all_test_pairs,
                &test_pairs,
                |path| settings.severity(rule, &contracts, "", path, analysis.selected),
            ));
        }
        let test_modules = if test_rules.is_empty() {
            None
        } else {
            Some(profile::time("test syntax", || {
                test_syntax::analyze(&source_pairs, &test_pairs)
            }))
        };
        if let Some(modules) = &test_modules {
            let _span = profile::span("test rules");
            outcomes.par_extend(
                modules
                    .par_iter()
                    .map(|module| analysis.test_file(&test_rules, module, &test_project)),
            );
        }
        let found = dependencies::deduplicate(outcomes.into_iter().flatten().collect());
        let mut by_path: HashMap<String, Vec<Violation>> = HashMap::new();
        for violation in found {
            if !ignores.hides(&violation) {
                by_path
                    .entry(violation.path.clone())
                    .or_default()
                    .push(violation);
            }
        }
        let parsed_by_path: HashMap<&str, &ParsedSource> = source_pairs
            .iter()
            .chain(&test_sources)
            .map(|(file, parsed)| (file.path.as_str(), *parsed))
            .collect();
        let python_files: Vec<(&SourceFile, Vec<Violation>)> = sources
            .iter()
            .chain(&all_tests)
            .chain(&test_support)
            .map(|file| (*file, by_path.remove(&file.path).unwrap_or_default()))
            .collect();
        let settle_span = profile::span("suppressions");
        let settled: Vec<(Vec<Violation>, usize)> = python_files
            .into_par_iter()
            .map(|(file, found)| {
                if found.is_empty() && !audit.is_active() {
                    return (found, 0);
                }
                match parsed_by_path.get(file.path.as_str()) {
                    Some(parsed) => settle(parsed, file, found, &audit, &names),
                    // Tests and test support no rule read are parsed only for their suppressions.
                    None => match unparsed_suppressions(file) {
                        Some(parsed) => settle(&parsed, file, found, &audit, &names),
                        None => (found, 0),
                    },
                }
            })
            .collect();
        drop(settle_span);
        let mut suppressed = 0;
        // YAML files and package directories hold no suppression comments.
        let mut violations: Vec<Violation> = by_path.into_values().flatten().collect();
        for (found, hidden) in settled {
            violations.extend(found);
            suppressed += hidden;
        }
        // The text each fix was planned against, so applying it can tell an edit since.
        let digests: BTreeMap<String, String> = violations
            .iter()
            .filter(|violation| violation.fix.is_some())
            .filter_map(|violation| {
                parsed_by_path.get(violation.path.as_str()).map(|parsed| {
                    (
                        violation.path.clone(),
                        analysis::dump::sha256_hex(&parsed.text.text),
                    )
                })
            })
            .collect();
        // Configuration findings come after suppressions, which cannot reach YAML.
        let configuration_span = profile::span("configuration findings");
        let mut configuration = Vec::new();
        if let Some((rule, severity)) =
            meta_rule("meta/missing-rule-policy").filter(|_| configuration_findings)
        {
            let inputs = PolicyInputs {
                catalog: &catalog,
                settings: &settings,
                contracts: &contracts,
                files: &files,
                request,
                configured: &configured,
            };
            configuration.extend(missing_rule_policies(&inputs, rule, severity));
        }
        if let Some((rule, severity)) =
            meta_rule("meta/uncovered-package-facade").filter(|_| configuration_findings)
            && configured.contains("api/prefer-facade-import")
        {
            let inputs = FacadeInputs {
                catalog: &catalog,
                settings: &settings,
                contracts: &contracts,
                files: &files,
                sources: &source_pairs,
                test_roots: &request.project.test_roots,
                include_type_checking: request.architecture.import_graph.include_type_checking,
                limit: request.max_uncovered_facade_callers,
            };
            let evidence: Vec<Violation> = uncovered_imports(&inputs)
                .into_iter()
                .filter(|evidence| !ignores.excludes(evidence))
                .collect();
            configuration.extend(uncovered_facades(&inputs, &evidence, rule, severity));
        }
        violations.extend(
            configuration
                .into_iter()
                .filter(|violation| !ignores.hides(violation)),
        );
        drop(configuration_span);
        let coverage_span = profile::span("coverage report");
        let mut coverage = coverage_report::facts(&ReportInputs {
            request,
            files: &files,
            model: &model,
            contracts: &contracts,
            targets: &targets,
            sources: &source_pairs,
            ordering: report_ordering,
            test_modules: test_modules.as_deref().filter(|_| report_test_quality),
            coverage: &shared_coverage,
        })?;
        if !unresolved.is_empty() {
            coverage["unresolved_imports"] = Value::Array(unresolved);
        }
        if !startup.is_empty() {
            coverage["startup_loads"] = Value::Array(startup);
        }
        if !usage.is_empty() {
            let findings = dependencies::allowances::finish(
                usage,
                &mut coverage,
                configuration_findings,
                meta_rule("meta/unused-allowance"),
            );
            violations.extend(findings.into_iter().filter(|item| !ignores.hides(item)));
        }
        let unused_ignore = meta_rule("meta/unused-suppression").filter(|_| {
            configuration_findings
                && coverage["omitted_workspace_members"]
                    .as_array()
                    .is_none_or(Vec::is_empty)
        });
        let (ignored, usage, unused) = ignores.usage(request, &audit, unused_ignore);
        if !usage.is_empty() {
            coverage["ignores"] = Value::Array(usage);
        }
        violations.extend(unused.into_iter().filter(|item| !ignores.covers(item)));
        // An omitted workspace member's imports are unknown.
        if !coverage["omitted_workspace_members"]
            .as_array()
            .is_none_or(Vec::is_empty)
        {
            warnings.clear();
        }
        drop(coverage_span);
        Ok::<_, String>((
            violations, suppressed, ignored, warnings, coverage, digests, features,
        ))
    })()?;
    let _span = profile::span("build report");
    violations.sort_by(Violation::compare);
    // In a uv workspace every finding names the member that owns its file.
    let report: Vec<_> = violations
        .iter()
        .map(|violation| {
            let mut data = violation.to_json();
            // Configuration findings are judged after members are assigned, so they have none.
            let owned = !violation.path.is_empty()
                && !CONFIGURATION_FINDINGS.contains(&violation.code.as_str());
            if let Some(members) = members.as_ref().filter(|_| owned) {
                data["member"] = json!(analysis::workspace::member_for_path(
                    members,
                    &violation.path
                ));
            }
            data
        })
        .collect();
    let mut paths: Vec<String> = files
        .sources
        .values()
        .map(|source| source.path.clone())
        .chain(files.tests.keys().cloned())
        .chain(files.test_support.keys().cloned())
        .collect();
    if request.file_naming.checks_yaml() {
        paths.extend_from_slice(files.yaml_paths());
    }
    if !files.document_paths().is_empty() {
        paths.extend_from_slice(files.document_paths());
        paths.sort_unstable();
        paths.dedup();
    }
    Ok(Outcome {
        violations: report,
        suppressed,
        ignored,
        configuration_warnings: warnings,
        coverage,
        modules: files.sources.len(),
        paths,
        digests,
        baseline: None,
        empty,
        files: {
            let mut inventory = files.inventory(request.file_naming.checks_yaml());
            if !request.document_targets.is_empty() {
                inventory["document_briefs"] =
                    structure::document_briefs(request, &files, &ignores)?;
            }
            inventory
        },
        ownership_issues,
        features,
    })
}

/// Run `work` on a pool whose workers have all exited by the time it returns.
///
/// AST walks recurse, and a long operator chain nests as deep as it is long, so
/// workers get large stacks. Dropping a pool only asks them to stop, and on Windows
/// `ExitProcess` can then kill one inside the heap allocator, which leaves the
/// shutdown spinning forever. Scoped threads do not prevent this because a scope
/// can end before their thread-local teardown, so each OS thread is joined here.
fn with_analysis_pool<R: Send>(work: impl FnOnce() -> R + Send) -> Result<R, String> {
    let mut workers = Vec::new();
    // Workers carry the caller's name, so the profile tells a base revision's work apart.
    let scope = std::thread::current().name().unwrap_or("main").to_owned();
    let pool = rayon::ThreadPoolBuilder::new()
        .spawn_handler(|thread| {
            let worker = std::thread::Builder::new()
                .name(format!("{scope}-{}", thread.index()))
                .stack_size(ANALYSIS_STACK_BYTES)
                .spawn(move || thread.run())?;
            workers.push(worker);
            Ok(())
        })
        .build()
        .map_err(|error| error.to_string())?;
    let result = pool.install(work);
    let _span = profile::span("stop analysis pool");
    drop(pool);
    for worker in workers {
        worker
            .join()
            .map_err(|_| "an analysis worker panicked".to_owned())?;
    }
    Ok(result)
}

struct Analysis<'a> {
    active: &'a [&'a CatalogRule],
    project: rules::Project<'a>,
    settings: &'a Settings<'a>,
    selected: bool,
}

impl Analysis<'_> {
    fn file(&self, source: &SourceFile, parsed: &ParsedSource) -> Vec<Violation> {
        let mut found = Vec::new();
        for rule in self.active {
            for mut violation in rules::check(rule, source, parsed, self.project) {
                let severity = self.settings.severity(
                    rule,
                    self.project.contracts,
                    &source.module,
                    &source.path,
                    self.selected,
                );
                if let Some(severity) = severity {
                    violation.severity = severity.to_owned();
                    found.push(violation);
                }
            }
        }
        found
    }

    /// Source rules over a test module, which belongs to no package.
    fn test_source(
        &self,
        rules: &[&CatalogRule],
        test: &SourceFile,
        parsed: &ParsedSource,
    ) -> Vec<Violation> {
        let mut found = Vec::new();
        for rule in rules {
            let severity =
                self.settings
                    .severity(rule, self.project.contracts, "", &test.path, self.selected);
            let Some(severity) = severity else {
                continue;
            };
            for mut violation in rules::check(rule, test, parsed, self.project) {
                violation.severity = severity.to_owned();
                violation.source_module = None;
                found.push(violation);
            }
        }
        found
    }

    fn test_file(
        &self,
        test_rules: &[&CatalogRule],
        module: &TestModule<'_>,
        project: &TestProject<'_>,
    ) -> Vec<Violation> {
        let mut found = Vec::new();
        let mock_banned = project.mock_ban.is_some_and(|rule| {
            project
                .forbidden_mocks
                .iter()
                .any(|pattern| pattern.matches(module.path))
                && self
                    .settings
                    .severity(rule, self.project.contracts, "", module.path, self.selected)
                    .is_some()
        });
        for rule in test_rules {
            // A test belongs to no package, so package settings do not reach it.
            let severity = self.settings.severity(
                rule,
                self.project.contracts,
                "",
                module.path,
                self.selected,
            );
            let Some(severity) = severity else {
                continue;
            };
            for mut violation in testing::check(rule, module, project, mock_banned) {
                violation.severity = severity.to_owned();
                found.push(violation);
            }
        }
        found
    }
}

/// Apply the inline suppressions of one file and judge them with the meta rules.
fn settle(
    parsed: &ParsedSource,
    file: &SourceFile,
    mut found: Vec<Violation>,
    audit: &SuppressionAudit<'_>,
    names: &HashMap<&str, &str>,
) -> (Vec<Violation>, usize) {
    if !parsed.text.text.contains("smelt:") {
        return (found, 0);
    }
    let suppressions: Vec<Suppression> = suppressions::parse(parsed, &file.module, file.is_package)
        .into_iter()
        .map(|item| item.resolve_names(names))
        .collect();
    let mut usage = vec![0; suppressions.len()];
    found.retain(|violation| {
        if violation.code == STRICT_COVERAGE || CONFIG_ONLY_RULES.contains(&violation.code.as_str())
        {
            return true;
        }
        match suppressions.iter().position(|item| item.matches(violation)) {
            Some(index) => {
                usage[index] += 1;
                false
            }
            None => true,
        }
    });
    let hidden = usage.iter().sum();
    if audit.is_active() {
        let meta = audit.findings(&file.path, &parsed.text, &suppressions, &usage, &found);
        found.extend(meta);
    }
    (found, hidden)
}

/// A file read only for its suppression comments; `None` when it has none or
/// cannot be tokenized, as `tokenize` errors leave Python without suppressions.
fn unparsed_suppressions(file: &SourceFile) -> Option<ParsedSource> {
    let bytes = vfs::read(&file.absolute).ok()?;
    if !bytes.windows(6).any(|window| window == b"smelt:") {
        return None;
    }
    ParsedSource::read(file).ok()
}

impl Analysis<'_> {}

/// Parse every source; one that does not parse is an error when `strict`.
fn parse_sources(files: &[&SourceFile], strict: bool) -> Result<Vec<ParsedSource>, String> {
    let parsed: Vec<ParsedSource> = files
        .par_iter()
        .map(|file| ParsedSource::read_tolerant(file))
        .collect::<Result<_, _>>()?;
    if strict && let Some(error) = parsed.iter().find_map(|item| item.syntax_error.clone()) {
        return Err(error);
    }
    Ok(parsed)
}

fn parse_all(files: &[&SourceFile]) -> Result<Vec<ParsedSource>, String> {
    files
        .par_iter()
        .map(|file| ParsedSource::read(file))
        .collect()
}

fn path_patterns(patterns: &[String]) -> Result<Vec<PathPattern>, String> {
    patterns
        .iter()
        .map(|pattern| PathPattern::new(pattern))
        .collect()
}

struct Ignores<'a> {
    entries: Vec<IgnoreRule<'a>>,
}

struct IgnoreRule<'a> {
    entry: &'a config::IgnoreEntry,
    codes: BTreeSet<String>,
    modules: Vec<ModulePattern>,
    paths: Vec<PathPattern>,
    /// The findings this entry hid; one an earlier entry hides is not counted again.
    hidden: AtomicUsize,
    /// Whether the entry left out evidence another rule reads, which uses it too.
    excluded: AtomicBool,
}

impl<'a> Ignores<'a> {
    fn new(request: &'a Request, settings: &Settings) -> Result<Self, String> {
        let mut entries = Vec::with_capacity(request.ignore_entries.len());
        for entry in &request.ignore_entries {
            entries.push(IgnoreRule {
                entry,
                hidden: AtomicUsize::new(0),
                excluded: AtomicBool::new(false),
                codes: settings.matching_codes(&entry.rule),
                modules: entry
                    .modules
                    .iter()
                    .map(|pattern| ModulePattern::new(pattern))
                    .collect::<Result<_, _>>()?,
                paths: entry
                    .paths
                    .iter()
                    .map(|pattern| PathPattern::new(pattern))
                    .collect::<Result<_, _>>()?,
            });
        }
        Ok(Self { entries })
    }

    /// The first entry that matches `violation`.
    fn matching(&self, violation: &Violation) -> Option<&IgnoreRule<'a>> {
        // Strict coverage cannot be ignored; reasoned exclusions are the only way out.
        if violation.code == STRICT_COVERAGE {
            return None;
        }
        self.entries.iter().find(|entry| {
            entry.codes.contains(&violation.code)
                && (violation
                    .source_module
                    .as_deref()
                    .is_some_and(|module| entry.modules.iter().any(|p| p.matches(module)))
                    || entry.paths.iter().any(|p| p.matches(&violation.path)))
        })
    }

    /// Whether an entry matches `violation`, without counting it as hidden.
    fn covers(&self, violation: &Violation) -> bool {
        self.matching(violation).is_some()
    }

    /// Whether an entry leaves out `evidence`, a finding another rule reads; the
    /// entry is then in use although it hides no finding.
    fn excludes(&self, evidence: &Violation) -> bool {
        self.matching(evidence)
            .inspect(|entry| entry.excluded.store(true, Ordering::Relaxed))
            .is_some()
    }

    /// Whether an entry hides the finding `violation`, counted on that entry.
    fn hides(&self, violation: &Violation) -> bool {
        self.matching(violation)
            .inspect(|entry| {
                entry.hidden.fetch_add(1, Ordering::Relaxed);
            })
            .is_some()
    }

    /// How many findings the entries hid, each entry's count for the coverage
    /// report, and an unused-suppression finding per entry that hid nothing.
    ///
    /// An entry is judged only when `unused` is set, which a scoped run never
    /// does, and when the run executed every enabled rule the entry names.
    fn usage(
        &self,
        request: &Request,
        audit: &SuppressionAudit<'_>,
        unused: Option<(&CatalogRule, &str)>,
    ) -> (usize, Vec<Value>, Vec<Violation>) {
        let mut total = 0;
        let mut usage = Vec::with_capacity(self.entries.len());
        let mut found = Vec::new();
        for rule in &self.entries {
            let entry = rule.entry;
            let hidden = rule.hidden.load(Ordering::Relaxed);
            total += hidden;
            let source = request.policy_source(&entry.key);
            usage.push(json!({
                "key": entry.key, "source": source, "rule": entry.rule,
                "modules": entry.modules, "paths": entry.paths, "reason": entry.reason,
                "ignored": hidden,
            }));
            let checked = rule
                .codes
                .iter()
                .filter(|code| audit.enabled.contains(code.as_str()))
                .all(|code| audit.checked.contains(code.as_str()));
            let used = hidden > 0 || rule.excluded.load(Ordering::Relaxed);
            if let Some((meta, severity)) = unused.filter(|_| !used && checked) {
                found.push(Violation {
                    code: meta.code.clone(),
                    rule: meta.name.clone(),
                    category: meta.category.clone(),
                    severity: severity.to_owned(),
                    message: format!("unused ignore entry {} ({})", entry.key, entry.rule),
                    path: source,
                    line: None,
                    column: None,
                    end_line: None,
                    end_column: None,
                    source_module: None,
                    target_module: None,
                    import_chain: Vec::new(),
                    feature: None,
                    layer: None,
                    edge: None,
                    expected: json!({
                        "key": entry.key, "rule": entry.rule, "modules": entry.modules,
                        "paths": entry.paths, "reason": entry.reason,
                    }),
                    hint: Some(
                        if rule.codes.iter().all(|code| code == STRICT_COVERAGE) {
                            "Strict coverage cannot be ignored. Give the files a policy \
                             or a reasoned `project.exclude` entry, then remove this entry."
                        } else {
                            "Remove the entry; no finding of its rule lies in its paths or \
                             modules. A pattern that matches no file hides nothing."
                        }
                        .to_owned(),
                    ),
                    fix: None,
                });
            }
        }
        (total, usage, found)
    }
}

#[cfg(test)]
mod tests {
    use super::with_analysis_pool;
    use std::cell::RefCell;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static EXITED: AtomicUsize = AtomicUsize::new(0);

    struct CountOnExit;

    impl Drop for CountOnExit {
        fn drop(&mut self) {
            EXITED.fetch_add(1, Ordering::SeqCst);
        }
    }

    thread_local! {
        static GUARD: RefCell<Option<CountOnExit>> = const { RefCell::new(None) };
    }

    #[test]
    fn analysis_pool_workers_have_exited_when_it_returns() {
        let workers = with_analysis_pool(|| {
            rayon::broadcast(|_| GUARD.with(|guard| *guard.borrow_mut() = Some(CountOnExit)));
            rayon::current_num_threads()
        })
        .expect("the pool starts");

        assert_eq!(EXITED.load(Ordering::SeqCst), workers);
    }
}
