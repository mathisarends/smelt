//! layout/forbidden-docstring: class and function docstrings and loose strings under a
//! package's `docstrings` convention.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{import_bindings, qualified_name};
use crate::checker::analysis::edits::is_docstring;
use crate::checker::files::SourceFile;
use crate::checker::rules::exports::static_export_declarations;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{ExceptHandler, Expr, ModModule, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

// Re-export chains and class hierarchies are short; a longer one is more likely a cycle.
const MAX_HOPS: usize = 8;

const DOCSTRING_HINT: &str = "Say it in the name, the types and a test named after the \
    behavior, then delete the docstring. A docstring a library reads at runtime, such as a \
    tool description, stays when style.docstring_readers lists its decorator or base class.";
const API_HINT: &str = "Only definitions a package initializer exports, their public methods \
    and the contracts of interfaces keep docstrings: a Protocol with its members and the \
    abstract methods of an abstract class. An implementation does not repeat the contract.";

/// Bases that make a class a Protocol, whose members are all part of its contract.
const PROTOCOLS: [&str; 2] = ["typing.Protocol", "typing_extensions.Protocol"];
const ABSTRACT_BASE: &str = "abc.ABC";
const ABSTRACT_META: &str = "abc.ABCMeta";
const ABSTRACT_METHODS: [&str; 4] = [
    "abc.abstractmethod",
    "abc.abstractproperty",
    "abc.abstractclassmethod",
    "abc.abstractstaticmethod",
];
const ATTRIBUTE_HINT: &str = "Python does not store an attribute docstring; it is a comment. \
    Name and type the field so it explains itself, and move a constraint into validation and \
    a test.";
const STRING_HINT: &str =
    "A string statement outside a docstring position does nothing at runtime; delete it.";

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let governed: Vec<(&SourceFile, &ParsedSource, bool)> = context
        .sources
        .iter()
        .map(|(file, parsed)| (*file, *parsed, false))
        .chain(
            context
                .tests
                .iter()
                .map(|(file, parsed)| (*file, *parsed, true)),
        )
        .filter(|(file, _, _)| {
            context
                .contracts
                .policy_for(&file.module, "docstrings")
                .is_some_and(|policy| matches!(policy.value.as_str(), Some("api" | "forbid")))
        })
        .collect();
    if governed.is_empty() {
        return Vec::new();
    }
    let project = Project::new(context.sources, context.tests);
    governed
        .into_iter()
        .flat_map(|(file, parsed, test)| check_file(context, &project, (file, parsed), test))
        .collect()
}

fn check_file<'a>(
    context: &StructureContext<'a>,
    project: &Project,
    (file, parsed): (&'a SourceFile, &'a ParsedSource),
    test: bool,
) -> Vec<StructureFinding> {
    let Some(policy) = context.contracts.policy_for(&file.module, "docstrings") else {
        return Vec::new();
    };
    let mode = policy.value.as_str().unwrap_or_default();
    let readers: HashSet<String> = context
        .contracts
        .policy_for(&file.module, "docstring_readers")
        .and_then(|readers| readers.value.as_array())
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(|name| project.canonical(name))
        .collect();
    let tree = parsed.module();
    let mut walk = Walk {
        module: &file.module,
        project,
        readers,
        names: Names::new(tree, file),
        api: mode == "api" && !test,
        found: Vec::new(),
    };
    walk.body(&tree.body, Scope::Module, true);
    walk.found
        .into_iter()
        .map(|(statement, kind, definition)| {
            let (line, column) = parsed.text.position(usize::from(statement.start()));
            let (end_line, end_column) = parsed.text.position(usize::from(statement.end()));
            let (message, hint) = match kind {
                "attribute" if mode == "api" => (
                    format!(
                        "{} keeps attribute docstrings only on the exported API and Protocols",
                        policy.label
                    ),
                    ATTRIBUTE_HINT.to_owned(),
                ),
                "attribute" => (
                    format!("{} forbids attribute docstrings", policy.label),
                    ATTRIBUTE_HINT.to_owned(),
                ),
                "string" => (
                    format!(
                        "{} forbids string statements outside a docstring position",
                        policy.label
                    ),
                    STRING_HINT.to_owned(),
                ),
                _ if mode == "api" => (
                    format!(
                        "{} keeps docstrings only on the exported API and interfaces",
                        policy.label
                    ),
                    format!("{API_HINT} {DOCSTRING_HINT}"),
                ),
                _ => (
                    format!("{} forbids docstrings", policy.label),
                    DOCSTRING_HINT.to_owned(),
                ),
            };
            StructureFinding {
                message,
                path: file.path.clone(),
                position: Some((line, column + 1)),
                end_line: Some(end_line),
                end_column: Some(end_column + 1),
                source_module: (!test).then(|| file.module.clone()),
                expected: json!({
                    "contract": policy.contract,
                    "docstrings": mode,
                    "kind": kind,
                    "definition": definition,
                    "automatic_rewrite": false,
                }),
                hint,
                ..StructureFinding::default()
            }
        })
        .collect()
}

/// Imports and class bases across the project, for following names to their definitions.
struct Project {
    /// `module.local` to the absolute name the module imported it as.
    imports: HashMap<String, String>,
    /// The canonical names of definitions a package initializer exports.
    exported: HashSet<String>,
    /// A class's canonical name to the canonical names of its bases.
    bases: HashMap<String, Vec<String>>,
}

impl Project {
    fn new(
        sources: &[(&SourceFile, &ParsedSource)],
        tests: &[(&SourceFile, &ParsedSource)],
    ) -> Self {
        let mut imports = HashMap::new();
        for (file, parsed) in sources {
            for (local, target) in import_bindings(parsed.module(), &file.module, file.is_package) {
                imports.insert(format!("{}.{local}", file.module), target);
            }
        }
        let mut project = Self {
            imports,
            exported: HashSet::new(),
            bases: HashMap::new(),
        };
        let mut exported = HashSet::new();
        for (file, parsed) in sources.iter().filter(|(file, _)| file.is_package) {
            for name in public_names(parsed.module(), file) {
                exported.insert(project.canonical(&format!("{}.{name}", file.module)));
            }
        }
        let mut bases = HashMap::new();
        for (file, parsed) in sources.iter().chain(tests) {
            let names = Names::new(parsed.module(), file);
            for statement in &parsed.module().body {
                if let Stmt::ClassDef(node) = statement {
                    let qualified = format!("{}.{}", file.module, node.name);
                    let found = class_bases(node, &names)
                        .into_iter()
                        .map(|base| project.canonical(&base))
                        .collect();
                    bases.insert(qualified, found);
                }
            }
        }
        project.exported = exported;
        project.bases = bases;
        project
    }

    /// Where a name is defined, following imports through the modules that pass it on.
    fn canonical(&self, name: &str) -> String {
        let mut current = name.to_owned();
        for _ in 0..MAX_HOPS {
            match self.imports.get(&current) {
                Some(target) if *target != current => current.clone_from(target),
                _ => break,
            }
        }
        current
    }

    /// Whether a class named `name`, or a class it derives from, is a docstring reader.
    fn reads(&self, name: &str, readers: &HashSet<String>, depth: usize) -> bool {
        readers.contains(name)
            || (depth < MAX_HOPS
                && self.bases.get(name).is_some_and(|bases| {
                    bases
                        .iter()
                        .any(|base| self.reads(base, readers, depth + 1))
                }))
    }
}

/// The names a package initializer exports: `__all__`, or else its public bindings.
fn public_names(tree: &ModModule, file: &SourceFile) -> Vec<String> {
    if let Some((exports, declarations)) = static_export_declarations(tree)
        && declarations > 0
    {
        return exports.into_iter().map(str::to_owned).collect();
    }
    let mut names: Vec<String> = import_bindings(tree, &file.module, true)
        .into_keys()
        .map(str::to_owned)
        .collect();
    names.extend(tree.body.iter().filter_map(|statement| match statement {
        Stmt::ClassDef(node) => Some(node.name.to_string()),
        Stmt::FunctionDef(node) => Some(node.name.to_string()),
        _ => None,
    }));
    names.retain(|name| !name.starts_with('_'));
    names
}

/// How a module names what it imports and defines at the top level.
struct Names<'a> {
    module: &'a str,
    imported: HashMap<&'a str, String>,
    defined: HashSet<&'a str>,
}

impl<'a> Names<'a> {
    fn new(tree: &'a ModModule, file: &'a SourceFile) -> Self {
        let defined = tree
            .body
            .iter()
            .filter_map(|statement| match statement {
                Stmt::ClassDef(node) => Some(node.name.as_str()),
                Stmt::FunctionDef(node) => Some(node.name.as_str()),
                _ => None,
            })
            .collect();
        Self {
            module: &file.module,
            imported: import_bindings(tree, &file.module, file.is_package),
            defined,
        }
    }

    /// The absolute name an expression refers to, if it is a name or attribute chain.
    fn qualify(&self, expression: &Expr) -> Option<String> {
        let target = match expression {
            Expr::Call(call) => call.func.as_ref(),
            Expr::Subscript(item) => item.value.as_ref(),
            other => other,
        };
        if let Expr::Name(node) = target
            && self.defined.contains(node.id.as_str())
        {
            return Some(format!("{}.{}", self.module, node.id));
        }
        qualified_name(target, &self.imported)
    }
}

fn class_bases(node: &StmtClassDef, names: &Names<'_>) -> Vec<String> {
    node.bases()
        .iter()
        .filter_map(|base| names.qualify(base))
        .collect()
}

#[derive(Clone, Copy)]
enum Scope {
    Module,
    /// `api`: the class belongs to the exported API; `keeps`: its attribute docstrings stay;
    /// `contract`: what the class declares for its implementations.
    Class {
        api: bool,
        keeps: bool,
        contract: Contract,
    },
    Function,
}

/// What a class declares for its implementations to fulfil, which `api` documents.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Contract {
    None,
    /// A Protocol: every member belongs to the contract.
    Protocol,
    /// An abstract class: its abstract methods are the contract.
    Abstract,
}

struct Walk<'a, 'p> {
    module: &'a str,
    project: &'p Project,
    readers: HashSet<String>,
    names: Names<'a>,
    api: bool,
    found: Vec<(&'a Stmt, &'static str, Option<String>)>,
}

impl<'a> Walk<'a, '_> {
    /// Check a body; `slot` says whether its first statement is a docstring position.
    fn body(&mut self, body: &'a [Stmt], scope: Scope, slot: bool) {
        for (index, statement) in body.iter().enumerate() {
            if is_docstring(statement) {
                if slot && index == 0 {
                    continue;
                }
                let attribute = !matches!(scope, Scope::Function)
                    && index > 0
                    && matches!(
                        body[index - 1],
                        Stmt::Assign(_) | Stmt::AnnAssign(_) | Stmt::TypeAlias(_)
                    );
                let kept = attribute
                    && match scope {
                        Scope::Class { keeps, .. } => keeps,
                        Scope::Module => self.exports_assignment(&body[index - 1]),
                        Scope::Function => false,
                    };
                if !kept {
                    let kind = if attribute { "attribute" } else { "string" };
                    self.found.push((statement, kind, None));
                }
                continue;
            }
            match statement {
                Stmt::FunctionDef(node) => {
                    let api = self.is_api(node.name.as_str(), scope);
                    let member = match scope {
                        Scope::Class {
                            contract: Contract::Protocol,
                            ..
                        } => true,
                        Scope::Class {
                            contract: Contract::Abstract,
                            ..
                        } => self.is_abstract(node),
                        _ => false,
                    };
                    let reader = node.decorator_list.iter().any(|decorator| {
                        self.names
                            .qualify(&decorator.expression)
                            .is_some_and(|name| {
                                self.readers.contains(&self.project.canonical(&name))
                            })
                    });
                    self.definition(&node.body, node.name.as_str(), api || reader || member);
                    self.body(&node.body, Scope::Function, true);
                }
                Stmt::ClassDef(node) => {
                    let api = self.is_api(node.name.as_str(), scope);
                    let reader = class_bases(node, &self.names).iter().any(|base| {
                        self.project
                            .reads(&self.project.canonical(base), &self.readers, 0)
                    });
                    let contract = self.contract(node);
                    self.definition(
                        &node.body,
                        node.name.as_str(),
                        api || reader || contract != Contract::None,
                    );
                    self.body(
                        &node.body,
                        Scope::Class {
                            api,
                            keeps: api || reader || contract == Contract::Protocol,
                            contract,
                        },
                        true,
                    );
                }
                other => {
                    for nested in nested_bodies(other) {
                        self.body(nested, scope, false);
                    }
                }
            }
        }
    }

    fn definition(&mut self, body: &'a [Stmt], name: &str, kept: bool) {
        if let Some(first) = body.first()
            && is_docstring(first)
            && !kept
        {
            self.found.push((first, "docstring", Some(name.to_owned())));
        }
    }

    /// Whether a module-level assignment binds a name the exported API includes.
    fn exports_assignment(&self, statement: &Stmt) -> bool {
        let target = match statement {
            Stmt::Assign(node) if node.targets.len() == 1 => &node.targets[0],
            Stmt::AnnAssign(node) => node.target.as_ref(),
            Stmt::TypeAlias(node) => node.name.as_ref(),
            _ => return false,
        };
        matches!(target, Expr::Name(name) if self.is_api(name.id.as_str(), Scope::Module))
    }

    /// Under `api`, the contract a class declares for its implementations. A class that
    /// derives from an interface without declaring its own is an implementation.
    fn contract(&self, node: &StmtClassDef) -> Contract {
        if !self.api {
            return Contract::None;
        }
        let bases: Vec<String> = class_bases(node, &self.names)
            .iter()
            .map(|base| self.project.canonical(base))
            .collect();
        if bases.iter().any(|base| PROTOCOLS.contains(&base.as_str())) {
            return Contract::Protocol;
        }
        let metaclass = node.keywords().iter().any(|keyword| {
            keyword
                .arg
                .as_ref()
                .is_some_and(|name| name.as_str() == "metaclass")
                && self
                    .qualified(&keyword.value)
                    .is_some_and(|name| name == ABSTRACT_META)
        });
        let declares = node.body.iter().any(
            |statement| matches!(statement, Stmt::FunctionDef(method) if self.is_abstract(method)),
        );
        if metaclass || declares || bases.iter().any(|base| base == ABSTRACT_BASE) {
            Contract::Abstract
        } else {
            Contract::None
        }
    }

    fn is_abstract(&self, node: &StmtFunctionDef) -> bool {
        node.decorator_list.iter().any(|decorator| {
            self.qualified(&decorator.expression)
                .is_some_and(|name| ABSTRACT_METHODS.contains(&name.as_str()))
        })
    }

    /// Where the name an expression refers to is defined.
    fn qualified(&self, expression: &Expr) -> Option<String> {
        self.names
            .qualify(expression)
            .map(|name| self.project.canonical(&name))
    }

    fn is_api(&self, name: &str, scope: Scope) -> bool {
        self.api
            && match scope {
                Scope::Module => self
                    .project
                    .exported
                    .contains(&format!("{}.{name}", self.module)),
                Scope::Class { api, .. } => api && !name.starts_with('_'),
                Scope::Function => false,
            }
    }
}

/// The statement bodies inside a compound statement other than a definition.
fn nested_bodies(statement: &Stmt) -> Vec<&[Stmt]> {
    match statement {
        Stmt::If(node) => std::iter::once(node.body.as_slice())
            .chain(
                node.elif_else_clauses
                    .iter()
                    .map(|clause| clause.body.as_slice()),
            )
            .collect(),
        Stmt::For(node) => vec![&node.body, &node.orelse],
        Stmt::While(node) => vec![&node.body, &node.orelse],
        Stmt::With(node) => vec![&node.body],
        Stmt::Try(node) => std::iter::once(node.body.as_slice())
            .chain(node.handlers.iter().map(|handler| {
                let ExceptHandler::ExceptHandler(handler) = handler;
                handler.body.as_slice()
            }))
            .chain([node.orelse.as_slice(), node.finalbody.as_slice()])
            .collect(),
        Stmt::Match(node) => node.cases.iter().map(|case| case.body.as_slice()).collect(),
        _ => Vec::new(),
    }
}
