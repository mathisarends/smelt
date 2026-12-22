//! What a `smelt context` argument names: a feature, module, package, test,
//! document or the path of a file that does not exist yet.
use super::document::Document;
use crate::checker::analysis::architecture::{ArchitectureModel, ModuleInfo};
use crate::checker::analysis::coverage::{Coverage, CoverageEntry};
use crate::checker::config::{Request, paths};
use crate::checker::files::{FileIndex, is_identifier};
use crate::checker::ignores::Ignores;
use crate::checker::rules::structure::document_briefs;
use crate::checker::vfs;
use serde_json::Value;
use std::cell::OnceCell;
use std::path::{Component, Path, PathBuf};

const INITIALIZER: &str = "__init__";

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum TargetKind {
    Project,
    Feature,
    Package,
    Module,
    Test,
    Document,
}

impl TargetKind {
    pub(super) fn name(self) -> &'static str {
        match self {
            Self::Project => "project",
            Self::Feature => "feature",
            Self::Package => "package",
            Self::Module => "module",
            Self::Test => "test",
            Self::Document => "document",
        }
    }
}

pub(super) struct Target {
    pub(super) kind: TargetKind,
    pub(super) feature: Option<String>,
    pub(super) module: Option<String>,
    pub(super) path: Option<String>,
    /// Whether the file does not exist yet.
    pub(super) planned: bool,
    pub(super) document: Option<Document>,
}

impl Target {
    pub(super) fn project() -> Self {
        Self {
            kind: TargetKind::Project,
            feature: None,
            module: None,
            path: None,
            planned: false,
            document: None,
        }
    }

    fn file(kind: TargetKind, path: &str) -> Self {
        Self {
            kind,
            path: Some(path.to_owned()),
            ..Self::project()
        }
    }

    /// The architecture role of the target's module in `model`.
    pub(super) fn info(&self, model: &ArchitectureModel<'_>) -> Option<ModuleInfo> {
        let module = self.module.as_deref()?;
        if self.planned {
            let path = self.path.as_deref().unwrap_or_default();
            return model.planned_info(module, stem(path) == Some(INITIALIZER));
        }
        model.info(module).map(std::borrow::Cow::into_owned)
    }
}

/// The discovered files and architecture a target is looked up in.
pub(super) struct Project<'a> {
    pub(super) request: &'a Request,
    pub(super) files: &'a FileIndex,
    pub(super) model: &'a ArchitectureModel<'a>,
    documents: Value,
    /// The files no source root selects, listed for the first target that needs them.
    unselected: OnceCell<Coverage>,
}

impl<'a> Project<'a> {
    pub(super) fn new(
        request: &'a Request,
        files: &'a FileIndex,
        model: &'a ArchitectureModel<'a>,
        ignores: &Ignores<'_>,
    ) -> Result<Self, String> {
        Ok(Self {
            request,
            files,
            model,
            documents: document_briefs(request, files, ignores)?,
            unselected: OnceCell::new(),
        })
    }

    /// The target `raw` names when typed in `cwd`.
    pub(super) fn resolve(&self, cwd: &Path, raw: &str) -> Result<Target, String> {
        let named = self.is_feature(raw) || self.files.path_for_module(raw).is_some();
        let raw = if named {
            raw.to_owned()
        } else {
            project_path(&self.request.root, cwd, raw)
        };
        let path = raw.trim_matches('/');
        if path.ends_with(".md")
            && let Some(brief) = self.documents.get(path)
        {
            let document = Document::new(self.request, path, brief.clone());
            return Ok(Target {
                planned: document.planned(),
                document: Some(document),
                ..Target::file(TargetKind::Document, path)
            });
        }
        if self.is_test_path(path) {
            return Ok(Target {
                planned: !self.exists(path),
                ..Target::file(TargetKind::Test, path)
            });
        }
        if matches!(path, "" | ".") {
            return Ok(Target::project());
        }
        if self.is_feature(&raw) {
            return Ok(Target {
                kind: TargetKind::Feature,
                feature: Some(raw),
                ..Target::project()
            });
        }
        if let Some(target) = self.selected(self.files.path_for_module(&raw).unwrap_or(path)) {
            return Ok(target);
        }
        if let Some(entry) = self.unselected(|entry| {
            entry.path == path || entry.module.as_deref() == Some(raw.as_str())
        })? {
            return Ok(Target {
                module: entry.module.clone(),
                ..Target::file(TargetKind::Module, &entry.path)
            });
        }
        self.planned(path)
            .ok_or_else(|| format!("\"{raw}\" is neither a feature nor a source path"))
    }

    /// The coverage entry of a module target.
    pub(super) fn coverage_of(&self, target: &Target) -> Result<Option<CoverageEntry>, String> {
        let Some(path) = target.path.as_deref() else {
            return Ok(None);
        };
        if let Some(source) = self.files.sources.values().find(|item| item.path == path) {
            return Coverage::of_source(source, self.files, self.model).map(Some);
        }
        Ok(self.unselected(|entry| entry.path == path)?.cloned())
    }

    /// Whether `path` is a test, test support or the place for one.
    pub(super) fn is_test_path(&self, path: &str) -> bool {
        path.ends_with(".py")
            && (self.files.test_support.contains_key(path)
                || self
                    .files
                    .is_test_path(path, &self.request.project.test_roots))
    }

    /// Whether the test path `path` is a helper instead of a test file.
    pub(super) fn is_test_support(&self, path: &str) -> bool {
        if self.files.test_support.contains_key(path) {
            return true;
        }
        let name = path.rsplit('/').next().unwrap_or(path);
        !self.files.tests.contains_key(path)
            && self.is_test_path(path)
            && name != "conftest.py"
            && !name.starts_with("test_")
            && !name.ends_with("_test.py")
    }

    fn is_feature(&self, name: &str) -> bool {
        self.model.feature_names().any(|feature| feature == name)
    }

    fn exists(&self, path: &str) -> bool {
        vfs::exists(&self.request.root.join(path))
    }

    fn feature_of(&self, module: &str) -> Option<String> {
        self.model.info(module)?.feature.clone()
    }

    /// The discovered module or package at `path`.
    fn selected(&self, path: &str) -> Option<Target> {
        let source = self
            .files
            .sources
            .values()
            .find(|source| source.path == path);
        let (kind, module) = match source {
            Some(source) => (TargetKind::Module, source.module.as_str()),
            None => (TargetKind::Package, self.package_at(path)?),
        };
        Some(Target {
            feature: self.feature_of(module),
            module: Some(module.to_owned()),
            ..Target::file(kind, path)
        })
    }

    fn package_at(&self, path: &str) -> Option<&'a str> {
        self.files
            .packages
            .iter()
            .find(|package| self.files.package_path(package) == Some(path))
            .map(String::as_str)
    }

    fn unselected(
        &self,
        wanted: impl Fn(&CoverageEntry) -> bool,
    ) -> Result<Option<&CoverageEntry>, String> {
        let coverage = match self.unselected.get() {
            Some(coverage) => coverage,
            None => {
                let project = &self.request.project;
                let built =
                    Coverage::unselected(self.files, project, self.request.strict_coverage)?;
                self.unselected.get_or_init(|| built)
            }
        };
        Ok(coverage.entries.iter().find(|entry| wanted(entry)))
    }

    /// A module that does not exist yet, below the closest package that does.
    fn planned(&self, path: &str) -> Option<Target> {
        let name = stem(path)?;
        if self.exists(path) {
            return None;
        }
        let is_package = name == INITIALIZER;
        let inner = path.strip_suffix(".py")?;
        let ancestors = std::iter::successors(inner.rsplit_once('/'), |(parent, _)| {
            parent.rsplit_once('/')
        })
        .map(|(parent, _)| parent);
        for parent in ancestors {
            let Some(package) = self.package_at(parent) else {
                continue;
            };
            let relative = inner.strip_prefix(parent)?.trim_start_matches('/');
            let mut segments: Vec<&str> = relative.split('/').collect();
            if !segments.iter().all(|segment| is_identifier(segment)) {
                continue;
            }
            if is_package {
                segments.pop();
            }
            segments.insert(0, package);
            let module = segments.join(".");
            let info = self.model.planned_info(&module, is_package);
            return Some(Target {
                feature: info.and_then(|info| info.feature),
                module: Some(module),
                planned: true,
                ..Target::file(TargetKind::Module, path)
            });
        }
        None
    }
}

/// The path `raw` names in the project when typed in `cwd`. A path outside the
/// project counts as relative to it, so `--config` works from elsewhere.
pub(super) fn project_path(root: &Path, cwd: &Path, raw: &str) -> String {
    paths::project_relative(root, cwd, raw).unwrap_or_else(|| {
        let parts: PathBuf = Path::new(raw)
            .components()
            .filter(|part| *part != Component::CurDir)
            .collect();
        paths::posix(&parts)
    })
}

/// The name of the Python file at `path` without its suffix.
fn stem(path: &str) -> Option<&str> {
    path.rsplit('/')
        .next()?
        .strip_suffix(".py")
        .filter(|stem| !stem.is_empty())
}
