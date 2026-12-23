//! What `smelt context` tells an agent before it edits a target: the rules that
//! apply there, each as one instruction with the configured limits and names.
mod document;
mod target;

use super::analysis::architecture::{ArchitectureModel, ModuleInfo};
use super::analysis::coverage::Status;
use super::analysis::mirror::Mirroring;
use super::analysis::python_target::PythonTargets;
use super::config::Request;
use super::config::load::LoadedConfig;
use super::contracts::Contracts;
use super::files::FileIndex;
use super::ignores::Ignores;
use super::rules::guidance::{Site, instruction};
use super::settings::{CatalogRule, Settings};
use super::{Failure, architecture_model, catalog, feature_names, with_files};
use document::Document;
use serde_json::{Value, json};
use std::path::Path;
use target::{Project, Target, TargetKind};

/// The rules a check runs on test files although they read any source.
const RULES_FOR_TEST_FILES: [&str; 7] = [
    "api/excess-package-import-paths",
    "api/forbidden-module-import",
    "api/prefer-facade-import",
    "layout/forbidden-comment",
    "layout/forbidden-docstring",
    "layout/import-style-convention",
    "meta/missing-tool-suppression-reason",
];
const FACADE_IMPORT: &str = "api/prefer-facade-import";

/// One rule that applies to a target, with what it asks for there.
#[derive(Clone, PartialEq, Eq, Hash)]
pub(crate) struct Entry {
    pub(crate) code: String,
    pub(crate) family: String,
    pub(crate) severity: String,
    pub(crate) instruction: String,
    /// Whether the rule applies to the target's tests instead of its source.
    pub(crate) tests: bool,
    /// Whether the instruction is worth reading without `--guide`.
    pub(crate) before_edit: bool,
}

impl Entry {
    fn applies_to(&self) -> &'static str {
        match (self.family.as_str(), self.tests) {
            ("docs", _) => "document",
            (_, true) => "tests",
            (_, false) => "source",
        }
    }
}

pub(crate) struct Guide {
    target: Target,
    layer: Option<String>,
    test_path: Option<String>,
    pub(crate) entries: Vec<Entry>,
    /// The coverage status of a module, or the word budget of a document.
    placement: String,
}

impl Guide {
    pub(crate) fn to_json(&self) -> Value {
        let target = &self.target;
        let mut data = json!({
            "target": {
                "kind": target.kind.name(),
                "feature": target.feature,
                "module": target.module,
                "path": target.path,
                "planned": target.planned,
            },
            "layer": self.layer,
            "test_path": self.test_path,
            "rules": self.entries.iter().map(|entry| json!({
                "rule": entry.code,
                "family": entry.family,
                "severity": entry.severity,
                "applies_to": entry.applies_to(),
                "instruction": entry.instruction,
            })).collect::<Vec<_>>(),
        });
        if let Some(document) = &target.document {
            data["document"] = document.to_json();
        }
        data
    }

    /// The title of the full guide and the facts below it.
    pub(crate) fn heading(&self) -> Vec<String> {
        let target = &self.target;
        let planned = self.planned();
        let path = target.path.as_deref().unwrap_or_default();
        let mut lines = vec![match target.kind {
            TargetKind::Project => "Guide: project".to_owned(),
            TargetKind::Feature => format!(
                "Guide: feature {}",
                target.feature.as_deref().unwrap_or_default()
            ),
            TargetKind::Document => format!("Guide: document {path}{planned}"),
            TargetKind::Test => format!("Guide: test {path}{planned}"),
            TargetKind::Package | TargetKind::Module => format!(
                "Guide: {} ({path}){planned}",
                target.module.as_deref().unwrap_or("None")
            ),
        }];
        if target.document.is_some() {
            lines.push(self.placement.clone());
        }
        lines.extend(self.layer.iter().map(|layer| format!("Layer: {layer}")));
        lines
    }

    /// The target, its placement and how many rules apply, in one line.
    pub(crate) fn summary(&self) -> String {
        let target = &self.target;
        let label = target
            .path
            .as_deref()
            .or(target.feature.as_deref())
            .unwrap_or("project");
        let mut parts = vec![format!("{label}{}", self.planned())];
        parts.extend(self.layer.iter().map(|layer| format!("layer {layer}")));
        if !self.placement.is_empty() {
            parts.push(self.placement.clone());
        }
        if let Some(path) = self.mirrored_test() {
            parts.push(format!("tests {path}"));
        }
        let total = self.entries.len();
        let noun = if total == 1 { "rule" } else { "rules" };
        parts.push(format!("{total} {noun}"));
        parts.join(" · ")
    }

    /// The title above the rules for the target's tests; a test file has none.
    pub(crate) fn tests_title(&self) -> Option<String> {
        (self.target.kind != TargetKind::Test).then(|| match &self.test_path {
            Some(path) => format!("Tests ({path})"),
            None => "Tests".to_owned(),
        })
    }

    fn planned(&self) -> &'static str {
        if self.target.planned {
            " [planned]"
        } else {
            ""
        }
    }

    fn mirrored_test(&self) -> Option<&str> {
        self.test_path
            .as_deref()
            .filter(|_| self.target.kind != TargetKind::Test)
    }
}

/// The guides of one invocation, with what validates its configuration.
pub(crate) struct Guides {
    pub(crate) guides: Vec<Guide>,
    /// The discovered sources and packages.
    pub(crate) modules: Value,
    /// The name of each resolved contract and the package it matched.
    pub(crate) contracts: Vec<(String, String)>,
    /// The features each architecture found, by workspace member; "" is the root.
    pub(crate) features: Vec<(String, Vec<String>)>,
}

/// The guide of each of the `targets` as typed in `cwd`, or of the project
/// without one. No rule runs, and only a target's own source is read.
pub(crate) fn guides(
    loaded: &LoadedConfig,
    cwd: &Path,
    targets: &[String],
) -> Result<Guides, String> {
    let mut request = Request::from_loaded(loaded, Vec::new())?;
    request.document_targets = targets
        .iter()
        .filter(|raw| raw.ends_with(".md"))
        .map(|raw| target::project_path(&request.root, cwd, raw))
        .collect();
    with_files(&request, |files| {
        write(&request, &files, cwd, targets).map_err(Failure::from)
    })
    .map_err(|failure| match failure {
        Failure::Message(message) => message,
        Failure::Config(error) => error.render(),
    })
}

fn write(
    request: &Request,
    files: &FileIndex,
    cwd: &Path,
    targets: &[String],
) -> Result<Guides, String> {
    let catalog = catalog(&request.plans)?;
    let settings = Settings::new(&catalog, request);
    let ignores = Ignores::new(request, &settings)?;
    let model = architecture_model(request, files);
    let author = Author {
        project: Project::new(request, files, &model, &ignores)?,
        catalog: &catalog,
        settings,
        ignores: &ignores,
        contracts: Contracts::resolve(request, files)?,
        python: PythonTargets::new(
            &files.root,
            &request.project.source_roots,
            request.project.python_version.as_deref(),
        ),
    };
    let guides = if targets.is_empty() {
        vec![author.guide(Target::project())?]
    } else {
        targets
            .iter()
            .map(|raw| author.guide(author.project.resolve(cwd, raw)?))
            .collect::<Result<_, _>>()?
    };
    Ok(Guides {
        guides,
        modules: files.modules(),
        contracts: author
            .contracts
            .resolved
            .iter()
            .map(|contract| (contract.name.to_owned(), contract.package.to_owned()))
            .collect(),
        features: feature_names(request, &model),
    })
}

/// Writes the guides of one project.
struct Author<'a> {
    project: Project<'a>,
    catalog: &'a [CatalogRule],
    settings: Settings<'a>,
    ignores: &'a Ignores<'a>,
    contracts: Contracts<'a>,
    python: PythonTargets,
}

impl<'a> Author<'a> {
    fn guide(&self, target: Target) -> Result<Guide, String> {
        if let Some(document) = &target.document {
            let entries = self.document_entries(&target, document);
            let placement = document.summary();
            return Ok(Guide {
                target,
                layer: None,
                test_path: None,
                entries,
                placement,
            });
        }
        if target.kind == TargetKind::Test {
            let path = target.path.clone().unwrap_or_default();
            let model = self.project.model;
            let rules = self.test_file_rules(&path);
            let entries = self.entries(rules, &self.site(model, "", Some(&path), None));
            return Ok(Guide {
                target,
                layer: None,
                test_path: Some(path),
                entries,
                placement: String::new(),
            });
        }
        let model = self.governing_model(&target);
        let info = target.info(model);
        let module = target
            .module
            .clone()
            .or_else(|| Some(model.feature_package_for(target.feature.as_deref()?)))
            .unwrap_or_default();
        let path = target.path.as_deref();
        let source_rules = self.catalog.iter().filter(|rule| {
            rule.scope != "test" && (rule.scope != "project" || target.kind == TargetKind::Project)
        });
        let site = self.site(model, &module, path, info.as_ref());
        let mut entries = self.entries(source_rules, &site);
        let test_path = self.mirrored_test(&target);
        let test_rules = self.catalog.iter().filter(|rule| rule.scope == "test");
        let tests = self.site(model, "", test_path.as_deref(), None);
        entries.extend(self.entries(test_rules, &tests));
        let placement = self.placement(&target, model, info.as_ref())?;
        Ok(Guide {
            layer: info.and_then(|info| info.layer),
            target,
            test_path,
            entries,
            placement,
        })
    }

    fn site<'s>(
        &'s self,
        model: &'s ArchitectureModel<'a>,
        module: &'s str,
        path: Option<&'s str>,
        info: Option<&'s ModuleInfo>,
    ) -> Site<'s> {
        Site {
            request: self.project.request,
            files: self.project.files,
            contracts: &self.contracts,
            python: &self.python,
            model,
            module,
            path,
            info,
        }
    }

    fn entries<'r>(
        &'r self,
        rules: impl IntoIterator<Item = &'r CatalogRule>,
        site: &Site<'_>,
    ) -> Vec<Entry> {
        let test_file = site.module.is_empty()
            && site
                .path
                .is_some_and(|path| self.project.is_test_path(path));
        rules
            .into_iter()
            .filter_map(|rule| {
                let severity = self.severity(rule, site.module, site.path)?;
                let tests = rule.scope == "test";
                Some(Entry {
                    instruction: instruction(rule, site)?,
                    code: rule.code.clone(),
                    family: rule.category.clone(),
                    severity,
                    tests: test_file || tests,
                    before_edit: rule.before_edit || (test_file && !tests),
                })
            })
            .collect()
    }

    fn severity(&self, rule: &CatalogRule, module: &str, path: Option<&str>) -> Option<String> {
        let rule = self.catalog.iter().find(|item| item.code == rule.code)?;
        self.settings
            .severity(
                rule,
                &self.contracts,
                module,
                path.unwrap_or_default(),
                false,
            )
            .map(str::to_owned)
    }

    fn document_entries(&self, target: &Target, document: &Document) -> Vec<Entry> {
        self.catalog
            .iter()
            .filter(|rule| document.applies(&rule.code))
            .filter_map(|rule| {
                Some(Entry {
                    severity: self.severity(rule, "", target.path.as_deref())?,
                    instruction: document.instruction(rule),
                    code: rule.code.clone(),
                    family: rule.category.clone(),
                    tests: rule.scope == "test",
                    before_edit: true,
                })
            })
            .collect()
    }

    /// The rules a check runs on the test file `path`: test support holds no
    /// tests, so only the rules for any test source read it.
    fn test_file_rules(&self, path: &str) -> Vec<&'a CatalogRule> {
        if self.project.files.is_excluded(path) {
            return Vec::new();
        }
        let ignored = |code: &str| {
            (code == FACADE_IMPORT && path.ends_with("/__init__.py"))
                || self
                    .ignores
                    .entries
                    .iter()
                    .any(|entry| entry.codes.contains(code) && entry.matches_path(path))
        };
        let support = self.project.is_test_support(path);
        self.catalog
            .iter()
            .filter(|rule| {
                RULES_FOR_TEST_FILES.contains(&rule.code.as_str())
                    || (!support && rule.scope == "test")
            })
            .filter(|rule| !ignored(&rule.code))
            .collect()
    }

    /// The architecture that classifies the target: its member's in a workspace.
    fn governing_model(&self, target: &Target) -> &'a ArchitectureModel<'a> {
        let model = self.project.model;
        let package = || Some(model.feature_package_for(target.feature.as_deref()?));
        match target.module.clone().or_else(package) {
            Some(module) => model.part_for(&module),
            None => model,
        }
    }

    /// Where `tests.mirror` puts the test of a module.
    fn mirrored_test(&self, target: &Target) -> Option<String> {
        let request = self.project.request;
        let path = target.path.as_deref()?;
        if request.tests.layout != "mirror"
            || target.kind != TargetKind::Module
            || path.rsplit('/').next() == Some("__init__.py")
        {
            return None;
        }
        let module = target.module.as_deref()?;
        let (root, _) = module.split_once('.')?;
        let roots = &request.project.root_packages;
        let mirroring = Mirroring::new(self.project.files, &request.tests, roots);
        request
            .project
            .test_roots
            .iter()
            .map(|test_root| test_root.trim_matches('/'))
            .find(|test_root| {
                mirroring
                    .member_roots(test_root)
                    .iter()
                    .any(|name| name == root)
            })
            .map(|test_root| mirroring.target(test_root, module))
    }

    /// Whether the architecture governs a module, and why not.
    fn placement(
        &self,
        target: &Target,
        model: &ArchitectureModel<'_>,
        info: Option<&ModuleInfo>,
    ) -> Result<String, String> {
        if target.kind != TargetKind::Module {
            return Ok(String::new());
        }
        if target.planned {
            let layers_declared = !model.config.layers.is_empty();
            let governed = info.is_some_and(|info| info.is_governed(layers_declared));
            return Ok(if governed {
                Status::Governed.name().to_owned()
            } else {
                format!(
                    "{} · Planned placement; no source has been analyzed at this path yet.",
                    Status::Unclassified.name()
                )
            });
        }
        let Some(entry) = self.project.coverage_of(target)? else {
            return Ok(String::new());
        };
        let status = entry.status.name();
        Ok(match entry.status {
            Status::Excluded | Status::Uncovered | Status::Unclassified => format!(
                "{status} · {}",
                entry
                    .reason
                    .as_deref()
                    .filter(|reason| !reason.is_empty())
                    .unwrap_or("Review placement with --verbose")
            ),
            Status::Governed | Status::Facade | Status::TestSupport => status.to_owned(),
        })
    }
}
