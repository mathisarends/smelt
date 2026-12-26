//! modeling/missing-dataclass-option: `modeling/missing-dataclass-option`.
mod members;
use super::frozen_collections::mutable_collection;
use super::structure::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{FileBindings, dotted_tail};
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::edits::fix;
use crate::checker::analysis::instances::Value as Bound;
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::source::ParsedSource;
use members::Target;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprContext, ModModule, Stmt, StmtClassDef};
use ruff_text_size::{Ranged, TextSize};
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

/// `dir(builtins)` on CPython 3.14 with `site` loaded, sorted.
pub(super) const BUILTIN_NAMES: [&str; 160] = [
    "ArithmeticError",
    "AssertionError",
    "AttributeError",
    "BaseException",
    "BaseExceptionGroup",
    "BlockingIOError",
    "BrokenPipeError",
    "BufferError",
    "BytesWarning",
    "ChildProcessError",
    "ConnectionAbortedError",
    "ConnectionError",
    "ConnectionRefusedError",
    "ConnectionResetError",
    "DeprecationWarning",
    "EOFError",
    "Ellipsis",
    "EncodingWarning",
    "EnvironmentError",
    "Exception",
    "ExceptionGroup",
    "False",
    "FileExistsError",
    "FileNotFoundError",
    "FloatingPointError",
    "FutureWarning",
    "GeneratorExit",
    "IOError",
    "ImportError",
    "ImportWarning",
    "IndentationError",
    "IndexError",
    "InterruptedError",
    "IsADirectoryError",
    "KeyError",
    "KeyboardInterrupt",
    "LookupError",
    "MemoryError",
    "ModuleNotFoundError",
    "NameError",
    "None",
    "NotADirectoryError",
    "NotImplemented",
    "NotImplementedError",
    "OSError",
    "OverflowError",
    "PendingDeprecationWarning",
    "PermissionError",
    "ProcessLookupError",
    "PythonFinalizationError",
    "RecursionError",
    "ReferenceError",
    "ResourceWarning",
    "RuntimeError",
    "RuntimeWarning",
    "StopAsyncIteration",
    "StopIteration",
    "SyntaxError",
    "SyntaxWarning",
    "SystemError",
    "SystemExit",
    "TabError",
    "TimeoutError",
    "True",
    "TypeError",
    "UnboundLocalError",
    "UnicodeDecodeError",
    "UnicodeEncodeError",
    "UnicodeError",
    "UnicodeTranslateError",
    "UnicodeWarning",
    "UserWarning",
    "ValueError",
    "Warning",
    "WindowsError",
    "ZeroDivisionError",
    "_IncompleteInputError",
    "__build_class__",
    "__debug__",
    "__doc__",
    "__import__",
    "__loader__",
    "__name__",
    "__package__",
    "__spec__",
    "abs",
    "aiter",
    "all",
    "anext",
    "any",
    "ascii",
    "bin",
    "bool",
    "breakpoint",
    "bytearray",
    "bytes",
    "callable",
    "chr",
    "classmethod",
    "compile",
    "complex",
    "copyright",
    "credits",
    "delattr",
    "dict",
    "dir",
    "divmod",
    "enumerate",
    "eval",
    "exec",
    "exit",
    "filter",
    "float",
    "format",
    "frozenset",
    "getattr",
    "globals",
    "hasattr",
    "hash",
    "help",
    "hex",
    "id",
    "input",
    "int",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "license",
    "list",
    "locals",
    "map",
    "max",
    "memoryview",
    "min",
    "next",
    "object",
    "oct",
    "open",
    "ord",
    "pow",
    "print",
    "property",
    "quit",
    "range",
    "repr",
    "reversed",
    "round",
    "set",
    "setattr",
    "slice",
    "sorted",
    "staticmethod",
    "str",
    "sum",
    "super",
    "tuple",
    "type",
    "vars",
    "zip",
];
// These bases declare empty __slots__, so slots still pay off below them.
const SLOTTED_MODULES: [&str; 2] = ["abc", "typing"];

/// Names bound by imports from outside the project, and names defined inside it.
struct ExternalNames<'a> {
    imported: HashSet<&'a str>,
    local: HashSet<&'a str>,
}

impl ExternalNames<'_> {
    fn contains(&self, base: &Expr) -> bool {
        let root = match base {
            Expr::Subscript(_) | Expr::Attribute(_) => chain_root(base),
            other => other,
        };
        let Expr::Name(node) = root else {
            return false;
        };
        let name = node.id.as_str();
        self.imported.contains(name)
            || (!self.local.contains(name)
                && name != "object"
                && BUILTIN_NAMES.binary_search(&name).is_ok())
    }
}

fn chain_root(mut node: &Expr) -> &Expr {
    loop {
        node = match node {
            Expr::Subscript(item) => &item.value,
            Expr::Attribute(item) => &item.value,
            other => return other,
        };
    }
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let mut found = Vec::new();
    let mut conflicts = None;
    for (module, (source, parsed)) in context.sources.iter().enumerate() {
        let Some(origin) = context
            .contracts
            .policy_for(&source.module, "dataclass_options")
        else {
            continue;
        };
        let Some(required) = origin.value.as_array().filter(|items| !items.is_empty()) else {
            continue;
        };
        let required: Vec<&str> = required.iter().filter_map(Value::as_str).collect();
        let tree = parsed.module();
        let external = external_names(tree, &context.project.root_packages);
        let bindings = FileBindings::new(parsed);
        for statement in walk_statements(tree) {
            let Stmt::ClassDef(owner) = statement else {
                continue;
            };
            let mut missing = missing_options(owner, &required, &external);
            if missing.is_empty() {
                continue;
            }
            // Only a proposed repair needs evidence from other files.
            let evidence = if missing.contains(&"frozen") || missing.contains(&"slots") {
                conflicts
                    .get_or_insert_with(|| instance_conflicts(context))
                    .get(&(module, owner.start()))
            } else {
                None
            };
            // A write alone might be a bug. An explicit opt-out alone might be stale.
            if evidence.is_some_and(|uses| uses.write.is_some()) && explicitly_mutable(owner) {
                missing.retain(|option| *option != "frozen");
                if missing.is_empty() {
                    continue;
                }
            }
            let (repair, hint) = repair_options(&bindings, owner, &missing, evidence);
            let (line, column) = parsed.text.position(usize::from(parsed.class_start(owner)));
            found.push(StructureFinding {
                message: format!(
                    "Dataclass {} is missing {}; {} requires it",
                    owner.name,
                    spelled(&missing),
                    origin.label
                ),
                path: source.path.clone(),
                source_module: Some(source.module.clone()),
                position: Some((line, column + 1)),
                end_column: Some(column + 1),
                expected: json!({
                    "contract": origin.contract,
                    "class": owner.name.as_str(),
                    "dataclass_options": required,
                    "missing": missing,
                    "automatic_rewrite": repair.is_some(),
                }),
                hint,
                fix: repair,
                ..StructureFinding::default()
            });
        }
    }
    found
}

fn repair_options(
    bindings: &FileBindings<'_>,
    owner: &StmtClassDef,
    missing: &[&str],
    evidence: Option<&Conflicts>,
) -> (Option<Value>, String) {
    let mut allowed = missing.to_vec();
    let mut reasons = Vec::new();
    if missing.contains(&"frozen") {
        if let Some(write) = evidence.and_then(|uses| uses.write.as_ref()) {
            allowed.retain(|option| *option != "frozen");
            reasons.push(format!(
                "frozen=True would prevent the write to {write}. Replace the instance or declare intentional mutation with frozen=False instead of a suppression."
            ));
        } else if let Some(write) = evidence.and_then(|uses| uses.possible_write.as_ref()) {
            allowed.retain(|option| *option != "frozen");
            reasons.push(format!(
                "A descriptor given this class may expose an instance at {write}. Check the write before freezing."
            ));
        } else {
            let names = bindings.unshadowed(&["dict", "list", "set"]);
            for statement in &owner.body {
                if let Stmt::AnnAssign(field) = statement
                    && let Expr::Name(name) = field.target.as_ref()
                    && let Some((_, replacement)) =
                        mutable_collection(&field.annotation, &names, false, &|_| None)
                {
                    return (
                        None,
                        format!(
                            "{}.{} would stay mutable under frozen=True. Consider {replacement}, or keep the class mutable with a reasoned suppression.",
                            owner.name, name.id
                        ),
                    );
                }
            }
        }
    }
    if missing.contains(&"slots")
        && let Some(access) = evidence.and_then(|uses| uses.dictionary.as_ref())
    {
        reasons.push(format!(
            "slots=True may break {access}. Use declared fields or keep the instance dictionary with a reasoned suppression."
        ));
        return (None, reasons.join(" "));
    }
    if allowed.is_empty() {
        return (None, reasons.join(" "));
    }
    reasons.push(format!(
        "Add {} to the @dataclass decorator of {}.",
        spelled(&allowed),
        owner.name
    ));
    (rewrite(bindings.parsed, owner, &allowed), reasons.join(" "))
}

#[derive(Default)]
struct Conflicts {
    write: Option<String>,
    possible_write: Option<String>,
    dictionary: Option<String>,
}

type ClassId = (usize, TextSize);
type Instance<'a> = Bound<Target<'a>>;

fn explicitly_mutable(owner: &StmtClassDef) -> bool {
    dataclass_decorator(owner).is_some_and(|decorator| {
        matches!(decorator_keywords(decorator).get("frozen"), Some(Expr::BooleanLiteral(value)) if !value.value)
    })
}

/// Collect the first incompatible uses in source order. The defining module
/// and class offset distinguish homonyms, including nested classes.
fn instance_conflicts(context: &StructureContext<'_>) -> HashMap<ClassId, Conflicts> {
    let definitions = context.definitions();
    let mut found = HashMap::new();
    for (module, (source, parsed)) in context.sources.iter().enumerate() {
        let mut uses = InstanceUses {
            module,
            path: &source.path,
            bindings: FileBindings::new(parsed),
            definitions,
            owner: None,
            names: HashMap::new(),
            found: &mut found,
        };
        uses.visit_body(&parsed.module().body);
    }
    found
}

struct InstanceUses<'a, 'b> {
    module: usize,
    path: &'a str,
    bindings: FileBindings<'a>,
    definitions: &'b Definitions<'a>,
    owner: Option<&'a StmtClassDef>,
    names: HashMap<&'a str, Instance<'a>>,
    found: &'b mut HashMap<ClassId, Conflicts>,
}

impl<'a> InstanceUses<'a, '_> {
    fn annotation(&self, annotation: &Expr) -> Option<Instance<'a>> {
        members::annotated(self.definitions, self.module, annotation)
    }

    fn value(&self, expr: &Expr) -> Option<Instance<'a>> {
        match expr {
            Expr::Name(name) => self.names.get(name.id.as_str()).copied(),
            Expr::Subscript(item) => self.value(&item.value)?.item(&item.slice),
            Expr::Await(node) => self.value(&node.value),
            Expr::Call(call)
                if matches!(call.func.as_ref(), Expr::Name(name) if name.id.as_str() == "super")
                    && call.arguments.is_empty()
                    && self.bindings.unshadowed(&["super"]).contains_key("super") =>
            {
                let owner = self.names.get("self")?.instance()?;
                let [base] = owner.class.bases() else {
                    return None;
                };
                let parent = self.definitions.class_definition(owner.module, base)?;
                Some(Bound::Instance(Target::known(parent)))
            }
            Expr::Attribute(attr) => self.value(&attr.value)?.instance()?.member(
                self.definitions,
                attr.attr.as_str(),
                false,
            ),
            Expr::Call(call)
                if let Expr::Attribute(method) = call.func.as_ref()
                    && let Some(receiver) = self.value(&method.value) =>
            {
                if let Some(instance) = receiver.instance() {
                    instance.member(self.definitions, method.attr.as_str(), true)
                } else {
                    receiver.mapping_method(method.attr.as_str())
                }
            }
            _ => members::constructed(self.definitions, self.module, expr),
        }
    }

    fn receiver(expr: &Expr) -> String {
        match expr {
            Expr::Name(name) => name.id.to_string(),
            Expr::Attribute(attr) => format!("{}.{}", Self::receiver(&attr.value), attr.attr),
            Expr::Subscript(item) => format!("{}[...]", Self::receiver(&item.value)),
            Expr::Call(call) => format!("{}(...)", Self::receiver(&call.func)),
            _ => "...".to_owned(),
        }
    }

    fn location(&self, node: &Expr) -> String {
        let (line, _) = self
            .bindings
            .parsed
            .text
            .position(usize::from(node.start()));
        format!("{}:{line}", self.path)
    }
}

impl<'a> Visitor<'a> for InstanceUses<'a, '_> {
    fn visit_stmt(&mut self, node: &'a Stmt) {
        match node {
            Stmt::ClassDef(class) => {
                let outer = self.owner.replace(class);
                let names = std::mem::take(&mut self.names);
                self.visit_body(&class.body);
                self.names = names;
                self.owner = outer;
            }
            Stmt::FunctionDef(method) => {
                let names = std::mem::take(&mut self.names);
                let owner = self.owner.take();
                for (i, param) in method.parameters.iter_non_variadic_params().enumerate() {
                    let parameter = &param.parameter;
                    if let Some(class) = owner
                        && i == 0
                        && !method.decorator_list.iter().any(|d| {
                            matches!(
                                dotted_tail(&d.expression).as_str(),
                                "classmethod" | "staticmethod"
                            )
                        })
                    {
                        self.names.insert(
                            parameter.name.as_str(),
                            Bound::Instance(Target::known((self.module, class))),
                        );
                    } else if let Some(annotation) = parameter.annotation()
                        && let Some(class) = self.annotation(annotation)
                    {
                        self.names.insert(parameter.name.as_str(), class);
                    }
                }
                self.visit_body(&method.body);
                self.owner = owner;
                self.names = names;
            }
            Stmt::AnnAssign(binding) if let Expr::Name(name) = binding.target.as_ref() => {
                visitor::walk_stmt(self, node);
                if let Some(class) = self.annotation(&binding.annotation) {
                    self.names.insert(name.id.as_str(), class);
                }
            }
            Stmt::Assign(binding) => {
                let value = self.value(&binding.value);
                visitor::walk_stmt(self, node);
                if let Some(value) = value {
                    for target in &binding.targets {
                        if let Expr::Name(name) = target {
                            self.names.insert(name.id.as_str(), value);
                        }
                    }
                }
            }
            Stmt::For(loop_) => {
                self.visit_expr(&loop_.iter);
                let item = self
                    .value(&loop_.iter)
                    .and_then(|v| v.iterated(&loop_.target));
                self.visit_expr(&loop_.target);
                if let Some((name, value)) = item {
                    self.names.insert(name, value);
                }
                self.visit_body(&loop_.body);
                self.visit_body(&loop_.orelse);
            }
            _ => visitor::walk_stmt(self, node),
        }
    }

    fn visit_expr(&mut self, node: &'a Expr) {
        match node {
            Expr::Name(name) if matches!(name.ctx, ExprContext::Store | ExprContext::Del) => {
                self.names.remove(name.id.as_str());
            }
            Expr::Attribute(attr)
                if (matches!(attr.ctx, ExprContext::Store | ExprContext::Del)
                    || attr.attr.as_str() == "__dict__")
                    && let Some(Target {
                        module,
                        class,
                        uncertain,
                    }) = self.value(&attr.value).and_then(Bound::instance) =>
            {
                let write = matches!(attr.ctx, ExprContext::Store | ExprContext::Del);
                let access = format!("{} at {}", Self::receiver(node), self.location(node));
                let evidence = self.found.entry((module, class.start())).or_default();
                let declared = class.body.iter().any(|stmt| {
                    matches!(stmt, Stmt::AnnAssign(field) if matches!(field.target.as_ref(),
                        Expr::Name(name) if name.id.as_str() == attr.attr.as_str()))
                });
                if uncertain {
                    if write && declared {
                        evidence.possible_write.get_or_insert(access);
                    }
                    return;
                }
                if write {
                    evidence.write.get_or_insert_with(|| access.clone());
                }
                if attr.attr.as_str() == "__dict__" || !declared {
                    evidence.dictionary.get_or_insert(access);
                }
            }
            Expr::Call(call)
                if matches!(call.func.as_ref(), Expr::Name(name) if name.id.as_str() == "vars")
                    && let [receiver] = call.arguments.args.as_ref()
                    && let Some(Target { module, class, .. }) =
                        self.value(receiver).and_then(Bound::instance)
                    && self.bindings.unshadowed(&["vars"]).contains_key("vars") =>
            {
                let access = format!(
                    "vars({}) at {}",
                    Self::receiver(receiver),
                    self.location(node)
                );
                self.found
                    .entry((module, class.start()))
                    .or_default()
                    .dictionary
                    .get_or_insert(access);
            }
            Expr::Lambda(_) => {}
            _ => visitor::walk_expr(self, node),
        }
    }
}

fn spelled(options: &[&str]) -> String {
    let parts: Vec<String> = options.iter().map(|item| format!("{item}=True")).collect();
    parts.join(", ")
}

fn missing_options<'a>(
    owner: &StmtClassDef,
    required: &[&'a str],
    external: &ExternalNames<'_>,
) -> Vec<&'a str> {
    let Some(decorator) = dataclass_decorator(owner) else {
        return Vec::new();
    };
    let keywords = decorator_keywords(decorator);
    let mut missing = Vec::new();
    for option in required {
        let satisfied = keywords
            .get(option)
            .is_some_and(|value| !matches!(value, Expr::BooleanLiteral(item) if !item.value));
        if satisfied {
            continue;
        }
        let has_external_base = owner
            .arguments
            .iter()
            .flat_map(|arguments| arguments.args.iter())
            .any(|base| external.contains(base));
        if *option == "slots" && (has_external_base || caches_properties(owner)) {
            continue;
        }
        missing.push(*option);
    }
    missing
}

fn decorator_keywords(decorator: &Expr) -> HashMap<&str, &Expr> {
    let Expr::Call(call) = decorator else {
        return HashMap::new();
    };
    call.arguments
        .keywords
        .iter()
        .filter_map(|item| Some((item.arg.as_ref()?.as_str(), &item.value)))
        .collect()
}

/// `functools.cached_property` stores its value in `__dict__`, which slots remove.
fn caches_properties(owner: &StmtClassDef) -> bool {
    owner.body.iter().any(|method| {
        matches!(method, Stmt::FunctionDef(function) if function
            .decorator_list
            .iter()
            .any(|decorator| dotted_tail(&decorator.expression) == "cached_property"))
    })
}

fn dataclass_decorator(owner: &StmtClassDef) -> Option<&Expr> {
    owner
        .decorator_list
        .iter()
        .map(|decorator| &decorator.expression)
        .find(|expression| {
            let target = match expression {
                Expr::Call(call) => call.func.as_ref(),
                other => other,
            };
            dotted_tail(target) == "dataclass"
        })
}

/// Set each missing option to True on the dataclass decorator.
///
/// Unsafe: freezing, slotting or keyword-only construction breaks callers that
/// mutate instances, add attributes or pass fields positionally.
fn rewrite(parsed: &ParsedSource, owner: &StmtClassDef, missing: &[&str]) -> Option<Value> {
    let text = &parsed.text;
    let decorator = dataclass_decorator(owner)?;
    let options = spelled(missing);
    let mut edits = Vec::new();
    if let Expr::Call(call) = decorator {
        let arguments = &call.arguments;
        if arguments
            .keywords
            .iter()
            .any(|keyword| keyword.arg.is_none())
        {
            return None;
        }
        let present = decorator_keywords(decorator);
        let mut added = Vec::new();
        for option in missing {
            match present.get(option) {
                Some(value) => edits.push(text.replace(parsed.comprehension_range(value), "True")),
                None => added.push(*option),
            }
        }
        let last = arguments
            .args
            .iter()
            .map(|argument| parsed.comprehension_range(argument).end())
            .chain(arguments.keywords.iter().map(Ranged::end))
            .max();
        if !added.is_empty() {
            let listed = spelled(&added);
            if let Some(end) = last {
                edits.push(text.insert(usize::from(end), &format!(", {listed}")));
            } else {
                let end = usize::from(decorator.end());
                if !text.text[..end].ends_with(')') {
                    return None;
                }
                edits.push(text.insert(end - 1, &listed));
            }
        }
    } else {
        edits.push(text.insert(usize::from(decorator.end()), &format!("({options})")));
    }
    Some(fix(
        "unsafe",
        &format!("Set {options} on {}", owner.name),
        edits,
    ))
}

fn external_names<'a>(module: &'a ModModule, roots: &[String]) -> ExternalNames<'a> {
    let mut imported = HashSet::new();
    let mut local = HashSet::new();
    for statement in walk_statements(module) {
        match statement {
            Stmt::ImportFrom(node) => {
                let source = node.module.as_ref().map(|name| name.as_str());
                let target = match source {
                    Some(name) if node.level == 0 && is_external(name, roots) => &mut imported,
                    _ => &mut local,
                };
                target.extend(
                    node.names
                        .iter()
                        .map(|alias| alias.asname.as_ref().unwrap_or(&alias.name).as_str()),
                );
            }
            Stmt::Import(node) => {
                for alias in &node.names {
                    let bound = match &alias.asname {
                        Some(name) => name.as_str(),
                        None => alias.name.split('.').next().unwrap_or_default(),
                    };
                    if is_external(alias.name.as_str(), roots) {
                        imported.insert(bound);
                    } else {
                        local.insert(bound);
                    }
                }
            }
            Stmt::ClassDef(node) => {
                local.insert(node.name.as_str());
            }
            Stmt::Assign(node) => {
                if let [Expr::Name(target)] = node.targets.as_slice() {
                    local.insert(target.id.as_str());
                }
            }
            _ => {}
        }
    }
    ExternalNames { imported, local }
}

fn is_external(module: &str, roots: &[String]) -> bool {
    let top = module.split('.').next().unwrap_or(module);
    !roots.iter().any(|root| root == top) && !SLOTTED_MODULES.contains(&top)
}
