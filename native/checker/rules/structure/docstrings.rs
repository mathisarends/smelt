//! layout/forbidden-docstring: class and function docstrings and loose strings under a
//! package's `docstrings` convention.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::definitions::{MAX_HOPS, ModuleNames, ProjectImports};
use crate::checker::analysis::edits::is_docstring;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{ExceptHandler, Expr, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

const DOCSTRING_HINT: &str = "Say it in the name, the types and a test named after the \
    behavior, then delete the docstring. A docstring a library reads at runtime, such as a \
    tool description, stays when rules.layout/forbidden-docstring.readers lists its decorator or base class.";
const INTERFACES_HINT: &str = "Only interfaces keep docstrings: a Protocol with its members \
    and an abstract class with its abstract methods. An implementation does not repeat the \
    contract.";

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
const UNREAD_ATTRIBUTE_HINT: &str = "A docstring reader keeps this class's docstring, but no \
    base of the class is listed in rules.layout/forbidden-docstring.attribute_readers, so this string counts as \
    unread. Put the description where the reader takes it, such as a field description, or \
    delete it. List the base in rules.layout/forbidden-docstring.attribute_readers if it reads attribute \
    docstrings.";
const STRING_HINT: &str =
    "A string statement outside a docstring position does nothing at runtime; delete it.";

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let governed: Vec<(&SourceFile, &ParsedSource, bool)> = context
        .sources
        .iter()
        .map(|(file, parsed)| (*file, *parsed, false))
        .chain(
            context
                .test_sources
                .iter()
                .map(|(file, parsed)| (*file, *parsed, true)),
        )
        .filter(|(file, _, _)| {
            context
                .contracts
                .policy_for(&file.module, "docstrings")
                .is_some_and(|policy| {
                    matches!(policy.value.as_str(), Some("interfaces" | "forbid"))
                })
        })
        .collect();
    if governed.is_empty() {
        return Vec::new();
    }
    let project = Project::new(context.sources, context.test_sources);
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
    let readers = configured_readers(context, project, &file.module, "docstring_readers");
    // Omitted, the class readers keep attribute docstrings too.
    let attribute_readers = configured_readers(
        context,
        project,
        &file.module,
        "attribute_docstring_readers",
    )
    .unwrap_or_else(|| readers.clone().unwrap_or_default());
    let tree = parsed.module();
    let mut walk = Walk {
        project,
        readers: readers.unwrap_or_default(),
        attribute_readers,
        names: ModuleNames::new(tree, file),
        interfaces: mode == "interfaces",
        found: Vec::new(),
    };
    walk.body(&tree.body, Scope::Module, true);
    walk.found
        .into_iter()
        .map(|found| {
            let Found {
                statement,
                kind,
                definition,
                read,
            } = found;
            let (line, column) = parsed.text.position(usize::from(statement.start()));
            let (end_line, end_column) = parsed.text.position(usize::from(statement.end()));
            let attribute_hint = if read {
                UNREAD_ATTRIBUTE_HINT
            } else {
                ATTRIBUTE_HINT
            };
            let (message, hint) = match kind {
                "attribute" if mode == "interfaces" => (
                    format!(
                        "{} keeps attribute docstrings only on Protocols",
                        policy.label
                    ),
                    attribute_hint.to_owned(),
                ),
                "attribute" => (
                    format!("{} forbids attribute docstrings", policy.label),
                    attribute_hint.to_owned(),
                ),
                "string" => (
                    format!(
                        "{} forbids string statements outside a docstring position",
                        policy.label
                    ),
                    STRING_HINT.to_owned(),
                ),
                _ if mode == "interfaces" => (
                    format!("{} keeps docstrings only on interfaces", policy.label),
                    format!("{INTERFACES_HINT} {DOCSTRING_HINT}"),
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

/// The canonical names a reader option lists for `module`, or `None` where no scope sets it.
fn configured_readers(
    context: &StructureContext<'_>,
    project: &Project,
    module: &str,
    option: &str,
) -> Option<HashSet<String>> {
    let policy = context.contracts.policy_for(module, option)?;
    Some(
        policy
            .value
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .map(|name| project.imports.canonical(name))
            .collect(),
    )
}

/// Imports and class bases across the project, for following names to their definitions.
struct Project {
    imports: ProjectImports,
    /// A class's canonical name to the canonical names of its bases.
    bases: HashMap<String, Vec<String>>,
}

impl Project {
    fn new(
        sources: &[(&SourceFile, &ParsedSource)],
        tests: &[(&SourceFile, &ParsedSource)],
    ) -> Self {
        let imports = ProjectImports::new(sources);
        let mut bases = HashMap::new();
        for (file, parsed) in sources.iter().chain(tests) {
            let names = ModuleNames::new(parsed.module(), file);
            for statement in &parsed.module().body {
                if let Stmt::ClassDef(node) = statement {
                    let qualified = format!("{}.{}", file.module, node.name);
                    let found = class_bases(node, &names)
                        .into_iter()
                        .map(|base| imports.canonical(&base))
                        .collect();
                    bases.insert(qualified, found);
                }
            }
        }
        Self { imports, bases }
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

fn class_bases(node: &StmtClassDef, names: &ModuleNames<'_>) -> Vec<String> {
    node.bases()
        .iter()
        .filter_map(|base| names.qualify(base))
        .collect()
}

#[derive(Clone, Copy)]
enum Scope {
    Module,
    /// `keeps`: its attribute docstrings stay; `read`: a docstring reader keeps its class
    /// docstring; `contract`: what the class declares for its implementations.
    Class {
        keeps: bool,
        read: bool,
        contract: Contract,
    },
    Function,
}

/// What a class declares for its implementations to fulfil.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Contract {
    None,
    /// A Protocol: every member belongs to the contract.
    Protocol,
    /// An abstract class: its abstract methods are the contract.
    Abstract,
}

/// A reported string: its kind and the definition it documents. `read` marks an attribute
/// docstring in a class whose class docstring a docstring reader keeps.
struct Found<'a> {
    statement: &'a Stmt,
    kind: &'static str,
    definition: Option<String>,
    read: bool,
}

struct Walk<'a, 'p> {
    project: &'p Project,
    /// Read the docstrings of the functions they decorate and the classes deriving from them.
    readers: HashSet<String>,
    /// Read the attribute docstrings of the classes deriving from them.
    attribute_readers: HashSet<String>,
    names: ModuleNames<'a>,
    interfaces: bool,
    found: Vec<Found<'a>>,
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
                let kept = attribute && matches!(scope, Scope::Class { keeps: true, .. });
                if !kept {
                    let kind = if attribute { "attribute" } else { "string" };
                    self.found.push(Found {
                        statement,
                        kind,
                        definition: None,
                        read: attribute && matches!(scope, Scope::Class { read: true, .. }),
                    });
                }
                continue;
            }
            match statement {
                Stmt::FunctionDef(node) => {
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
                                self.readers
                                    .contains(&self.project.imports.canonical(&name))
                            })
                    });
                    self.definition(&node.body, node.name.as_str(), reader || member);
                    self.body(&node.body, Scope::Function, true);
                }
                Stmt::ClassDef(node) => {
                    let reader = self.derives_from(node, &self.readers);
                    let attribute_reader = self.derives_from(node, &self.attribute_readers);
                    let contract = self.contract(node);
                    self.definition(
                        &node.body,
                        node.name.as_str(),
                        reader || contract != Contract::None,
                    );
                    self.body(
                        &node.body,
                        Scope::Class {
                            keeps: attribute_reader || contract == Contract::Protocol,
                            read: reader,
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
            self.found.push(Found {
                statement: first,
                kind: "docstring",
                definition: Some(name.to_owned()),
                read: false,
            });
        }
    }

    /// Whether a class derives from one of `readers`, directly or through project classes.
    fn derives_from(&self, node: &StmtClassDef, readers: &HashSet<String>) -> bool {
        !readers.is_empty()
            && class_bases(node, &self.names).iter().any(|base| {
                self.project
                    .reads(&self.project.imports.canonical(base), readers, 0)
            })
    }

    /// Under `interfaces`, the contract a class declares for its implementations. A class that
    /// derives from an interface without declaring its own is an implementation.
    fn contract(&self, node: &StmtClassDef) -> Contract {
        if !self.interfaces {
            return Contract::None;
        }
        let bases: Vec<String> = class_bases(node, &self.names)
            .iter()
            .map(|base| self.project.imports.canonical(base))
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
            .map(|name| self.project.imports.canonical(&name))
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
