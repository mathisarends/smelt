//! Source discovery with the package rules of `smelt.analysis.files`.
use super::config::{Project, Request};
use super::gitignore::GitFiles;
use super::patterns::PathPattern;
use super::profile;
use super::vfs;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Component, Path, PathBuf};
use std::sync::OnceLock;

const SKIP_DIRS: [&str; 5] = ["__pycache__", ".git", ".venv", "venv", "node_modules"];
/// The files coding agents load as project instructions.
const INSTRUCTION_FILES: [&str; 2] = ["AGENTS.md", "CLAUDE.md"];
const TOOL_DIRS: [&str; 9] = [
    ".hg",
    ".svn",
    ".smelt_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".tox",
    ".nox",
    ".worktrees",
];

pub struct SourceFile {
    pub module: String,
    pub path: String,
    pub absolute: PathBuf,
    /// An `__init__.py`.
    pub is_package: bool,
}

/// One directory of a package: the package itself, or a namespace portion.
struct Portion {
    module: String,
    path: String,
    source_root: String,
}

pub struct DocumentBudget {
    pub glob: String,
    pub(crate) pattern: PathPattern,
    pub maximum: u64,
}

pub struct FileIndex {
    pub root: PathBuf,
    pub git: GitFiles,
    pub sources: BTreeMap<String, SourceFile>,
    /// Test files by project-relative path.
    pub tests: BTreeMap<String, SourceFile>,
    /// The other Python files below the test roots, by project-relative path:
    /// fakes, builders and other helpers the tests share. Only rules that do
    /// not read test functions check them, and they mirror no module.
    pub test_support: BTreeMap<String, SourceFile>,
    pub packages: Vec<String>,
    /// Packages without an initializer.
    pub namespace_packages: Vec<String>,
    /// The root packages that exist under a source root.
    pub found_roots: Vec<String>,
    /// Source modules in discovery order, which findings listing peers follow.
    pub source_order: Vec<String>,
    package_paths: HashMap<String, String>,
    /// Every directory of each package: one, or several namespace portions.
    package_parts: HashMap<String, Vec<String>>,
    /// The configured source root each package was found under.
    package_source_roots: HashMap<String, String>,
    /// The path of every module `project.exclude` hides. An excluded directory
    /// stands for everything below it.
    excluded_modules: HashMap<String, String>,
    /// The declared test root that owns each test, the most specific one.
    test_roots: HashMap<String, String>,
    /// The declared test root that owns each test support module.
    support_roots: HashMap<String, String>,
    default_source_root: String,
    exclude: Vec<PathPattern>,
    /// Every package directory in discovery order.
    portions: Vec<Portion>,
    /// Absent roots, excluding directories that exist but Git ignores.
    missing_root_packages: Vec<String>,
    yaml_paths: OnceLock<Vec<String>>,
    instructions: bool,
    pub(crate) document_budgets: Vec<DocumentBudget>,
    markdown: Vec<PathPattern>,
    include_markdown: bool,
    /// The Markdown files `docs.allow` permits; empty permits every file.
    allowed_documents: Vec<PathPattern>,
    include_forbidden: bool,
    document_paths: OnceLock<Vec<String>>,
    forbidden_names: Vec<String>,
    forbidden_directories: OnceLock<Vec<String>>,
}

impl FileIndex {
    pub fn discover(request: &Request) -> Result<Self, String> {
        Self::scan(
            &request.root,
            &request.project,
            request.workspace_packages.keys(),
        )
    }

    /// Discover the sources and tests the project settings describe below `root`.
    pub fn scan<'a>(
        root: &Path,
        project: &Project,
        members: impl Iterator<Item = &'a String> + Clone,
    ) -> Result<Self, String> {
        let document = |pattern: &String| PathPattern::document(pattern, members.clone());
        let root = vfs::canonicalize(root)
            .map_err(|error| format!("cannot resolve project root: {error}"))?;
        let exclude = project
            .exclude
            .iter()
            .map(|pattern| PathPattern::new(pattern))
            .collect::<Result<Vec<_>, _>>()?;
        let mut discovery = Discovery {
            git: GitFiles::discover(&root),
            root,
            exclude,
            excluded_modules: HashMap::new(),
            sources: BTreeMap::new(),
            portions: HashMap::new(),
            parts: HashMap::new(),
            found_roots: Vec::new(),
            missing_root_packages: Vec::new(),
            source_order: Vec::new(),
            ordered_portions: Vec::new(),
        };
        profile::time("list directories", || {
            let packages = project.source_roots.iter().flat_map(|source_root| {
                let base = discovery.root.join(source_root);
                project
                    .root_packages
                    .iter()
                    .map(move |package| base.join(package))
            });
            let tests = project
                .test_roots
                .iter()
                .map(|test| discovery.root.join(test));
            prefetch_python_directories(&packages.chain(tests).collect::<Vec<_>>(), &discovery.git);
        });
        profile::time("discover packages", || {
            project
                .root_packages
                .iter()
                .try_for_each(|package| discovery.package_root(package, &project.source_roots))
        })?;
        let TestFiles {
            tests,
            test_roots,
            support: test_support,
            support_roots,
        } = profile::time("discover tests", || discovery.tests(&project.test_roots));
        let namespace_packages = discovery
            .portions
            .iter()
            .filter(|(_, (_, has_init, _))| !has_init)
            .map(|(module, _)| module.clone())
            .collect();
        let package_source_roots: HashMap<String, String> = discovery
            .portions
            .iter()
            .map(|(module, (_, _, source_root))| (module.clone(), source_root.clone()))
            .collect();
        let package_paths: HashMap<String, String> = discovery
            .portions
            .into_iter()
            .map(|(module, (path, _, _))| (module, path))
            .collect();
        let mut packages: Vec<String> = package_paths.keys().cloned().collect();
        packages.sort();
        let portions = discovery.ordered_portions;
        Ok(Self {
            root: discovery.root,
            git: discovery.git,
            sources: discovery.sources,
            tests,
            test_support,
            packages,
            namespace_packages,
            found_roots: discovery.found_roots,
            source_order: discovery.source_order,
            package_paths,
            package_parts: discovery.parts,
            package_source_roots,
            excluded_modules: discovery.excluded_modules,
            test_roots,
            support_roots,
            default_source_root: project
                .source_roots
                .first()
                .cloned()
                .unwrap_or_else(|| ".".to_owned()),
            exclude: discovery.exclude,
            portions,
            missing_root_packages: discovery.missing_root_packages,
            yaml_paths: OnceLock::new(),
            instructions: project.instructions,
            markdown: project
                .markdown
                .iter()
                .map(document)
                .collect::<Result<_, _>>()?,
            include_markdown: false,
            allowed_documents: project
                .allowed_documents
                .iter()
                .map(document)
                .collect::<Result<_, _>>()?,
            include_forbidden: false,
            document_budgets: project
                .document_budgets
                .iter()
                .map(|(glob, &maximum)| {
                    Ok(DocumentBudget {
                        glob: glob.clone(),
                        pattern: document(glob)?,
                        maximum,
                    })
                })
                .collect::<Result<_, String>>()?,
            document_paths: OnceLock::new(),
            forbidden_names: project.forbidden_directories.clone(),
            forbidden_directories: OnceLock::new(),
        })
    }

    /// The discovered sources, packages and tests, which the engine indexes as found,
    /// with YAML files for file naming and documents selected by word budgets.
    pub fn inventory(&self, yaml: bool) -> Value {
        let mut inventory = self.modules();
        inventory["tests"] = self
            .tests
            .keys()
            .map(|path| json!({"path": path, "test_root": self.test_root(path)}))
            .collect();
        inventory["test_support"] = self
            .test_support
            .keys()
            .map(|path| json!({"path": path, "test_root": self.support_roots.get(path)}))
            .collect();
        inventory["yaml_paths"] = json!(if yaml { self.yaml_paths() } else { &[] });
        inventory["document_paths"] = json!(self.document_paths());
        inventory["forbidden_directories"] = json!(self.forbidden_directories());
        inventory
    }

    /// The discovered sources and packages, without a walk for other files.
    pub fn modules(&self) -> Value {
        let sources: Vec<Value> = self
            .source_order
            .iter()
            .filter_map(|module| self.sources.get(module))
            .map(|source| {
                json!({
                    "module": source.module,
                    "path": source.path,
                    "is_package": source.is_package,
                })
            })
            .collect();
        let packages: Vec<Value> = self
            .portions
            .iter()
            .map(|portion| {
                json!({
                    "module": portion.module,
                    "path": portion.path,
                    "source_root": portion.source_root,
                })
            })
            .collect();
        json!({
            "sources": sources,
            "packages": packages,
            "missing_root_packages": self.missing_root_packages,
        })
    }

    /// The test root that owns a discovered test.
    pub fn test_root(&self, path: &str) -> Option<&str> {
        self.test_roots.get(path).map(String::as_str)
    }

    /// The source root a discovered package was found under.
    pub fn package_source_root(&self, package: &str) -> Option<&str> {
        self.package_source_roots.get(package).map(String::as_str)
    }

    /// Whether `path` is a discovered test or lies below a declared test root.
    pub fn is_test_path(&self, path: &str, test_roots: &[String]) -> bool {
        self.tests.contains_key(path)
            || test_roots.iter().any(|root| {
                let root = root.trim_matches('/');
                root == "." || path == root || path.starts_with(&format!("{root}/"))
            })
    }

    /// The source root of the innermost package that contains `module`.
    pub fn source_root_dir(&self, module: &str) -> Option<&str> {
        let parts: Vec<&str> = module.split('.').collect();
        (1..=parts.len()).rev().find_map(|end| {
            self.package_source_roots
                .get(&parts[..end].join("."))
                .map(String::as_str)
        })
    }

    /// The expected project-relative path of `module`, whether or not it exists.
    pub fn module_to_path(&self, module: &str, package: bool) -> String {
        let root = self
            .source_root_dir(module)
            .unwrap_or(&self.default_source_root);
        let mut parts: Vec<&str> = root
            .trim_matches('/')
            .split('/')
            .filter(|part| !part.is_empty() && *part != ".")
            .collect();
        parts.extend(module.split('.'));
        format!("{}{}", parts.join("/"), if package { "/" } else { ".py" })
    }

    /// The initializer of a package or the file of a module, else the package directory.
    /// The directories of a package: one, or each portion of a namespace package.
    pub fn package_parts(&self, module: &str) -> &[String] {
        self.package_parts.get(module).map_or(&[], Vec::as_slice)
    }

    /// The modules `project.exclude` hides.
    pub fn excluded_modules(&self) -> impl Iterator<Item = &String> {
        self.excluded_modules.keys()
    }

    /// The innermost excluded module that is `name` or holds it.
    pub fn excluded_module<'n>(&self, name: &'n str) -> Option<&'n str> {
        if self.excluded_modules.is_empty() {
            return None;
        }
        std::iter::successors(Some(name), |module| Some(module.rsplit_once('.')?.0))
            .find(|module| self.excluded_modules.contains_key(*module))
    }

    /// Where a module lives: its file, every directory of a package, or the path
    /// `project.exclude` hides.
    pub fn module_locations(&self, module: &str) -> Vec<&str> {
        if let Some(source) = self.sources.get(module) {
            return vec![&source.path];
        }
        match self.package_parts(module) {
            [] => self
                .excluded_modules
                .get(module)
                .map(String::as_str)
                .into_iter()
                .collect(),
            parts => parts.iter().map(String::as_str).collect(),
        }
    }

    pub fn path_for_module(&self, module: &str) -> Option<&str> {
        self.sources
            .get(module)
            .map(|source| source.path.as_str())
            .or_else(|| self.package_path(module))
    }

    /// The first directory of a package.
    pub fn package_path(&self, package: &str) -> Option<&str> {
        self.package_paths.get(package).map(String::as_str)
    }

    /// YAML files below the root by name alone; their contents are never read.
    pub fn yaml_paths(&self) -> &[String] {
        self.yaml_paths.get_or_init(|| {
            self.discover_paths(|path, _| {
                path.extension()
                    .is_some_and(|suffix| suffix == "yaml" || suffix == "yml")
            })
        })
    }

    /// The outermost directories with a name `project.forbidden_directories` lists.
    /// A directory without a file below it does not count, because Git has none.
    pub fn forbidden_directories(&self) -> &[String] {
        self.forbidden_directories.get_or_init(|| {
            if self.forbidden_names.is_empty() {
                return Vec::new();
            }
            let files = self.discover_paths(|_, path| self.forbidden_parent(path).is_some());
            let directories: BTreeSet<&str> = files
                .iter()
                .filter_map(|path| self.forbidden_parent(path))
                .collect();
            directories.into_iter().map(str::to_owned).collect()
        })
    }

    /// The outermost forbidden directory that holds the file at `path`.
    fn forbidden_parent<'p>(&self, path: &'p str) -> Option<&'p str> {
        path.match_indices('/').find_map(|(end, _)| {
            let directory = &path[..end];
            let name = file_name(Path::new(directory));
            self.forbidden_names
                .iter()
                .any(|forbidden| forbidden == name)
                .then_some(directory)
        })
    }

    pub fn include_markdown(&mut self) {
        self.include_markdown = true;
        self.document_paths.take();
    }

    /// Also discover the Markdown files `docs.allow` does not permit.
    pub fn include_forbidden_documents(&mut self) {
        self.include_forbidden = true;
        self.document_paths.take();
    }

    /// Whether `docs.allow` permits `path`, or does not judge it.
    pub fn allows_document(&self, path: &str) -> bool {
        self.allowed_documents.is_empty()
            || !is_markdown_file(path)
            || self
                .allowed_documents
                .iter()
                .any(|pattern| pattern.matches(path))
    }

    pub fn is_markdown(&self, path: &str) -> bool {
        is_markdown_file(path) && self.markdown.iter().any(|pattern| pattern.matches(path))
    }

    pub fn markdown_paths(&self) -> impl Iterator<Item = &String> {
        self.document_paths()
            .iter()
            .filter(|path| self.is_markdown(path))
    }

    /// Whether `project.exclude` hides `path`.
    pub fn is_excluded(&self, path: &str) -> bool {
        self.exclude.iter().any(|pattern| pattern.matches(path))
    }

    pub fn excluded_document(&self, path: &str) -> bool {
        self.is_excluded(path)
            || path
                .split('/')
                .any(|part| SKIP_DIRS.contains(&part) || TOOL_DIRS.contains(&part))
    }

    pub fn document_paths(&self) -> &[String] {
        if !self.instructions
            && !self.include_markdown
            && !self.include_forbidden
            && self.document_budgets.is_empty()
        {
            return &[];
        }
        self.document_paths.get_or_init(|| {
            self.discover_paths(|path, relative| {
                (self.instructions && INSTRUCTION_FILES.contains(&file_name(path)))
                    || (self.include_markdown && self.is_markdown(relative))
                    || (self.include_forbidden && !self.allows_document(relative))
                    || self.document_budget(relative).is_some()
            })
        })
    }

    pub fn instruction_paths(&self) -> impl Iterator<Item = &String> {
        self.document_paths()
            .iter()
            .filter(|path| INSTRUCTION_FILES.contains(&file_name(Path::new(path))))
    }

    pub fn document_budget(&self, path: &str) -> Option<&DocumentBudget> {
        self.document_budgets
            .iter()
            .filter(|budget| budget.pattern.matches(path))
            .min_by_key(|budget| budget.maximum)
    }

    /// The files below the root that `keep` accepts, outside excluded and tool directories.
    fn discover_paths(&self, keep: impl Fn(&Path, &str) -> bool) -> Vec<String> {
        let mut found = BTreeSet::new();
        let mut visited = HashSet::new();
        let real = vfs::canonicalize(&self.root).unwrap_or_else(|_| self.root.clone());
        let mut pending = vec![(self.root.clone(), real)];
        while let Some((directory, resolved)) = pending.pop() {
            if !resolved.starts_with(&self.root) || !visited.insert(resolved.clone()) {
                continue;
            }
            let Ok(mut entries) = vfs::read_dir(&directory) else {
                continue;
            };
            entries.sort_by(|left, right| left.path.cmp(&right.path));
            for listed in entries {
                let entry = listed.path.clone();
                let Ok(inside) = entry.strip_prefix(&self.root) else {
                    continue;
                };
                let relative = posix_parts(inside).join("/");
                if self
                    .exclude
                    .iter()
                    .any(|pattern| pattern.matches(&relative))
                {
                    continue;
                }
                if listed_directory(&listed) {
                    let name = file_name(&entry);
                    if !SKIP_DIRS.contains(&name)
                        && !TOOL_DIRS.contains(&name)
                        && !self.git.skips(&entry, true)
                    {
                        let real = listed_real(&resolved, &listed);
                        pending.push((entry, real));
                    }
                } else if keep(&entry, &relative)
                    && !self.git.skips(&entry, false)
                    && listed_file_inside(&listed, &self.root)
                {
                    found.insert(relative);
                }
            }
        }
        found.into_iter().collect()
    }
}

/// Whether the document rules read `path` as Markdown.
pub fn is_markdown_file(path: &str) -> bool {
    path.ends_with(".md")
}

struct Discovery {
    git: GitFiles,
    root: PathBuf,
    exclude: Vec<PathPattern>,
    excluded_modules: HashMap<String, String>,
    sources: BTreeMap<String, SourceFile>,
    /// Package to its directory, whether it has an initializer, and its source root.
    portions: HashMap<String, (String, bool, String)>,
    /// Package to every directory found for it, in discovery order.
    parts: HashMap<String, Vec<String>>,
    found_roots: Vec<String>,
    missing_root_packages: Vec<String>,
    source_order: Vec<String>,
    ordered_portions: Vec<Portion>,
}

impl Discovery {
    fn package_root(&mut self, package: &str, source_roots: &[String]) -> Result<(), String> {
        // A later root naming the same directory owns it, like a dict comprehension.
        let mut candidates: Vec<(PathBuf, &str)> = Vec::new();
        let mut ignored = false;
        for source_root in source_roots {
            let directory = self.root.join(source_root).join(package);
            if !vfs::is_dir(&directory) || self.excluded(&self.relative(&directory)) {
                continue;
            }
            if self.git.skips(&directory, true) {
                ignored = true;
                continue;
            }
            let resolved = vfs::canonicalize(&directory).map_err(|error| error.to_string())?;
            match candidates.iter_mut().find(|(path, _)| *path == resolved) {
                Some(entry) => entry.1 = source_root,
                None => candidates.push((resolved, source_root)),
            }
        }
        let regular: Vec<(PathBuf, &str)> = candidates
            .iter()
            .filter(|(path, _)| self.initialized(path))
            .cloned()
            .collect();
        if regular.len() > 1 {
            let paths: Vec<String> = regular
                .iter()
                .map(|(path, _)| self.relative(path))
                .collect();
            return Err(format!("ambiguous package {package}: {}", paths.join(", ")));
        }
        // Python gives an ordinary package precedence over namespace portions.
        let selected = if regular.is_empty() {
            candidates
        } else {
            regular
        };
        if !selected.is_empty() {
            self.found_roots.push(package.to_owned());
        } else if !ignored {
            self.missing_root_packages.push(package.to_owned());
        }
        for (directory, source_root) in selected {
            self.walk_package(&directory, &directory, package, source_root)?;
        }
        Ok(())
    }

    fn initialized(&self, directory: &Path) -> bool {
        let init = directory.join("__init__.py");
        vfs::is_file(&init) && !self.git.skips(&init, false)
    }

    /// Add the package in `directory`, whose real path is `real`, with its modules.
    fn walk_package(
        &mut self,
        directory: &Path,
        real: &Path,
        module: &str,
        source_root: &str,
    ) -> Result<(), String> {
        let relative = resolved_relative_path(&self.root, real);
        if self.excluded(&relative) {
            self.excluded_modules
                .entry(module.to_owned())
                .or_insert(relative);
            return Ok(());
        }
        let has_init = self.initialized(directory);
        if let Some((previous, previous_init, _)) = self.portions.get(module)
            && (*previous_init || has_init)
        {
            return Err(format!(
                "ambiguous package {module}: {previous}, {relative}"
            ));
        }
        self.parts
            .entry(module.to_owned())
            .or_default()
            .push(relative.clone());
        self.ordered_portions.push(Portion {
            module: module.to_owned(),
            path: relative.clone(),
            source_root: source_root.to_owned(),
        });
        self.portions.entry(module.to_owned()).or_insert((
            relative,
            has_init,
            source_root.to_owned(),
        ));
        let mut entries = vfs::read_dir(directory).map_err(|error| error.to_string())?;
        entries.sort_by(|left, right| file_name(&left.path).cmp(file_name(&right.path)));
        for listed in entries {
            let entry = &listed.path;
            let name = file_name(entry).to_owned();
            if listed.is_dir() {
                if !SKIP_DIRS.contains(&name.as_str()) && is_identifier(&name) {
                    let child = listed_real(real, &listed);
                    if contains_python(entry, child.clone(), &self.git) {
                        self.walk_package(entry, &child, &format!("{module}.{name}"), source_root)?;
                    }
                }
            } else if entry.extension().is_some_and(|suffix| suffix == "py")
                && listed.is_file()
                && !self.git.skips(entry, false)
            {
                self.add_file(entry, &listed_real(real, &listed), module, &name)?;
            }
        }
        Ok(())
    }

    /// Add the module in `entry`, whose real path is `real`, to `package`.
    fn add_file(
        &mut self,
        entry: &Path,
        real: &Path,
        package: &str,
        name: &str,
    ) -> Result<(), String> {
        let relative = resolved_relative_path(&self.root, real);
        let stem = entry
            .file_stem()
            .and_then(|stem| stem.to_str())
            .unwrap_or_default();
        let module = if name == "__init__.py" {
            package.to_owned()
        } else if is_identifier(stem) {
            format!("{package}.{stem}")
        } else {
            return Ok(());
        };
        if self.excluded(&relative) {
            self.excluded_modules.entry(module).or_insert(relative);
            return Ok(());
        }
        if let Some(previous) = self.sources.get(&module) {
            return Err(format!(
                "ambiguous module {module}: {}, {relative}",
                previous.path
            ));
        }
        self.source_order.push(module.clone());
        self.sources.insert(
            module.clone(),
            SourceFile {
                module,
                path: relative,
                absolute: entry.to_path_buf(),
                is_package: name == "__init__.py",
            },
        );
        Ok(())
    }

    /// The Python files below the declared roots that are neither sources nor
    /// excluded: test files by their name, and every other one as test support.
    fn tests(&self, roots: &[String]) -> TestFiles {
        let source_paths: HashSet<&str> = self
            .sources
            .values()
            .map(|source| source.path.as_str())
            .collect();
        let mut found = TestFiles::default();
        // Broad roots first, so the most specific declared root owns a test.
        let mut ordered: Vec<(usize, &String)> = roots
            .iter()
            .map(|root| {
                let directory = self.root.join(root);
                let resolved = vfs::canonicalize(&directory).unwrap_or(directory);
                (resolved.components().count(), root)
            })
            .collect();
        ordered.sort();
        for (_, root) in ordered {
            let directory = self.root.join(root);
            if !vfs::is_dir(&directory) {
                continue;
            }
            for PythonFile { path, real } in python_files(&directory, &self.git) {
                let relative = resolved_relative_path(&self.root, &real);
                if source_paths.contains(relative.as_str()) || self.excluded(&relative) {
                    continue;
                }
                let stem = path
                    .file_stem()
                    .and_then(|stem| stem.to_str())
                    .unwrap_or_default();
                let name = file_name(&path);
                let is_test =
                    name == "conftest.py" || name.starts_with("test_") || stem.ends_with("_test");
                let module = relative
                    .strip_suffix(".py")
                    .unwrap_or(&relative)
                    .replace('/', ".");
                let file = SourceFile {
                    module,
                    path: relative.clone(),
                    absolute: path,
                    is_package: false,
                };
                // A more specific root lists a file again and becomes its owner.
                let owner = root.trim_matches('/').to_owned();
                if is_test {
                    found.test_roots.insert(relative.clone(), owner);
                    found.tests.insert(relative, file);
                } else {
                    found.support_roots.insert(relative.clone(), owner);
                    found.support.insert(relative, file);
                }
            }
        }
        found
    }

    fn excluded(&self, path: &str) -> bool {
        self.exclude.iter().any(|pattern| pattern.matches(path))
    }

    fn relative(&self, path: &Path) -> String {
        relative_path(&self.root, path)
    }
}

/// The Python files discovery found below the test roots, and the root owning each.
#[derive(Default)]
struct TestFiles {
    tests: BTreeMap<String, SourceFile>,
    test_roots: HashMap<String, String>,
    support: BTreeMap<String, SourceFile>,
    support_roots: HashMap<String, String>,
}

/// The POSIX path of `path` from the resolved `root`, with `..` for a path outside it.
pub fn relative_path(root: &Path, path: &Path) -> String {
    let resolved = vfs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    resolved_relative_path(root, &resolved)
}

/// `relative_path` of a path a walk already resolved, without resolving it again.
pub fn resolved_relative_path(root: &Path, resolved: &Path) -> String {
    if let Ok(inside) = resolved.strip_prefix(root) {
        return posix_parts(inside).join("/");
    }
    let shared = resolved
        .components()
        .zip(root.components())
        .take_while(|(left, right)| left == right)
        .count();
    if shared == 0 {
        // A different Windows drive has no relative path.
        let absolute = resolved.to_string_lossy().replace('\\', "/");
        return absolute
            .strip_prefix("//?/")
            .unwrap_or(&absolute)
            .to_owned();
    }
    let ups = root.components().count() - shared;
    let mut parts = vec!["..".to_owned(); ups];
    parts.extend(posix_parts(
        &resolved.components().skip(shared).collect::<PathBuf>(),
    ));
    parts.join("/")
}

fn posix_parts(path: &Path) -> Vec<String> {
    path.components()
        .filter_map(|component| match component {
            Component::Normal(part) => Some(part.to_string_lossy().into_owned()),
            _ => None,
        })
        .collect()
}

/// A Python file a walk found, and its real path.
pub struct PythonFile {
    pub path: PathBuf,
    pub real: PathBuf,
}

/// Python files below a directory, skipping tool directories and symlink cycles.
pub fn python_files(directory: &Path, git: &GitFiles) -> Vec<PythonFile> {
    let real = vfs::canonicalize(directory).unwrap_or_else(|_| directory.to_path_buf());
    let mut found = Vec::new();
    walk_python(directory, real, git, |path, real| {
        found.push(PythonFile { path, real });
        false
    });
    found
}

/// List the directories below `roots` that a Python walk visits, in parallel.
///
/// Walks list the same directories again from memory while a `vfs::ListingCache`
/// lives, and in the same order, so prefetching changes no result.
pub fn prefetch_python_directories(roots: &[PathBuf], git: &GitFiles) {
    let resolved: Vec<PathBuf> = roots
        .iter()
        .filter_map(|root| vfs::canonicalize(root).ok())
        .filter(|root| !git.skips(root, true))
        .collect();
    vfs::prefetch(&resolved, |entry| {
        let name = file_name(&entry.path);
        !SKIP_DIRS.contains(&name) && !name.starts_with('.') && !git.skips(&entry.path, true)
    });
}

/// Visit the Python files below `directory`, whose real path is `real`, until
/// `visit` returns true for one; it receives each file's path and real path.
///
/// A listing already holds the kind of each entry, so only links cost a
/// lookup, and an entry's real path is its parent's unless it is a link.
fn walk_python(
    directory: &Path,
    real: PathBuf,
    git: &GitFiles,
    mut visit: impl FnMut(PathBuf, PathBuf) -> bool,
) -> bool {
    let mut visited = HashSet::new();
    let mut pending = vec![(directory.to_path_buf(), real)];
    while let Some((parent, resolved)) = pending.pop() {
        if !visited.insert(resolved.clone()) || git.skips(&parent, true) {
            continue;
        }
        let Ok(entries) = vfs::read_dir(&parent) else {
            continue;
        };
        for entry in entries {
            let path = entry.path.clone();
            if listed_directory(&entry) {
                let name = file_name(&path);
                if !SKIP_DIRS.contains(&name) && !name.starts_with('.') {
                    let real = listed_real(&resolved, &entry);
                    pending.push((path, real));
                }
            } else if path.extension().is_some_and(|suffix| suffix == "py")
                && !git.skips(&path, false)
            {
                let real = listed_real(&resolved, &entry);
                if visit(path, real) {
                    return true;
                }
            }
        }
    }
    false
}

/// Whether a listed entry is a directory, following links as `Path::is_dir` does.
fn listed_directory(entry: &vfs::Entry) -> bool {
    entry.is_dir()
}

/// The real path of a listed entry below the real directory `parent`.
fn listed_real(parent: &Path, entry: &vfs::Entry) -> PathBuf {
    if entry.is_link() {
        vfs::canonicalize(&entry.path).unwrap_or_else(|_| entry.path.clone())
    } else {
        parent.join(entry.path.file_name().unwrap_or_default())
    }
}

fn file_name(path: &Path) -> &str {
    path.file_name()
        .and_then(|name| name.to_str())
        .unwrap_or_default()
}

/// Whether a listed entry is a file whose real path stays below `root`.
///
/// Its directory is already known to be inside, so only a link needs resolving.
fn listed_file_inside(entry: &vfs::Entry, root: &Path) -> bool {
    if entry.is_link() {
        vfs::is_file(&entry.path)
            && vfs::canonicalize(&entry.path).is_ok_and(|real| real.starts_with(root))
    } else {
        entry.is_file()
    }
}

/// Whether a directory whose real path is `real` holds a Python file below it.
fn contains_python(directory: &Path, real: PathBuf, git: &GitFiles) -> bool {
    walk_python(directory, real, git, |_, _| true)
}

/// `keyword.kwlist`: the names Python reserves and no binding can take.
pub const KEYWORDS: [&str; 35] = [
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue",
    "def", "del", "elif", "else", "except", "finally", "for", "from", "global", "if", "import",
    "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try", "while",
    "with", "yield",
];

/// `str.isidentifier`.
pub fn is_identifier(name: &str) -> bool {
    let mut chars = name.chars();
    chars
        .next()
        .is_some_and(|first| first == '_' || unicode_ident::is_xid_start(first))
        && chars.all(unicode_ident::is_xid_continue)
}
