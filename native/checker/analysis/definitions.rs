//! Where the names a module uses are defined, following imports through the modules that
//! pass them on.
pub mod open_mappings;

use super::bindings::{direct_import_bindings, import_bindings, qualified_name};
use super::nodes::parse_eval;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use open_mappings::Declarations;
use rayon::prelude::*;
use ruff_python_ast::{Expr, ModModule, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::Ranged;
use std::collections::{BTreeSet, HashMap, HashSet};

// Import chains, aliases and class hierarchies are short; a longer one is more likely a cycle.
pub const MAX_HOPS: usize = 8;

const OVERLOADS: [&str; 2] = ["typing.overload", "typing_extensions.overload"];
const TYPE_ALIASES: [&str; 2] = ["typing.TypeAlias", "typing_extensions.TypeAlias"];
const MAPPINGS: [&str; 7] = [
    "builtins.dict",
    "typing.Dict",
    "typing.Mapping",
    "typing.MutableMapping",
    "collections.abc.Mapping",
    "collections.abc.MutableMapping",
    "collections.OrderedDict",
];
const UNTYPED_VALUES: [&str; 3] = ["typing.Any", "typing_extensions.Any", "builtins.object"];
const UNIONS: [&str; 2] = ["typing.Optional", "typing.Union"];
/// Subscripts that qualify a declaration whose type is their first argument.
const QUALIFIERS: [&str; 9] = [
    "typing.Annotated",
    "typing_extensions.Annotated",
    "typing.Final",
    "typing.Required",
    "typing_extensions.Required",
    "typing.NotRequired",
    "typing_extensions.NotRequired",
    "typing.ReadOnly",
    "typing_extensions.ReadOnly",
];
/// Subscripts whose arguments are not the types of the values they hold.
const OPAQUE: [&str; 8] = [
    "typing.Callable",
    "collections.abc.Callable",
    "typing.Literal",
    "typing_extensions.Literal",
    "typing.TypeGuard",
    "typing_extensions.TypeGuard",
    "typing.TypeIs",
    "typing_extensions.TypeIs",
];

/// The imports of every project module.
pub struct ProjectImports {
    /// `module.local` to the absolute name the module imported it as.
    targets: HashMap<String, String>,
}

impl ProjectImports {
    pub fn new(sources: &[(&SourceFile, &ParsedSource)]) -> Self {
        let mut targets = HashMap::new();
        for (file, parsed) in sources {
            for (local, target) in import_bindings(parsed.module(), &file.module, file.is_package) {
                targets.insert(format!("{}.{local}", file.module), target);
            }
        }
        Self { targets }
    }

    fn of(modules: &[ModuleNames<'_>]) -> Self {
        let targets = modules
            .iter()
            .flat_map(|names| {
                names
                    .imported
                    .iter()
                    .map(|(local, target)| (format!("{}.{local}", names.module), target.clone()))
            })
            .collect();
        Self { targets }
    }

    /// Where a name is defined, following imports through the modules that pass it on.
    pub fn canonical(&self, name: &str) -> String {
        let mut current = name.to_owned();
        for _ in 0..MAX_HOPS {
            match self.targets.get(&current) {
                Some(target) if *target != current => current.clone_from(target),
                _ => break,
            }
        }
        current
    }
}

/// How a module names what it imports and defines at the top level.
pub struct ModuleNames<'a> {
    module: &'a str,
    imported: HashMap<&'a str, String>,
    defined: HashSet<&'a str>,
}

impl<'a> ModuleNames<'a> {
    pub fn new(tree: &'a ModModule, file: &'a SourceFile) -> Self {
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
    pub fn qualify(&self, expression: &Expr) -> Option<String> {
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

/// What a top-level statement binds a name to.
#[derive(Clone, Copy)]
pub enum Definition<'a> {
    Function(&'a StmtFunctionDef),
    Class(&'a StmtClassDef),
    /// The value of a type alias or of a plain assignment, which may be one.
    Value(&'a Expr),
    /// The annotation of a typed constant.
    Constant(&'a Expr),
}

/// A definition and the module whose names its expressions use.
#[derive(Clone, Copy)]
pub struct Located<'a> {
    pub module: usize,
    pub definition: Definition<'a>,
}

/// The functions, classes and aliases every project module defines at its top level.
pub struct Definitions<'a> {
    modules: Vec<ModuleNames<'a>>,
    imports: ProjectImports,
    /// Canonical name to its only definition; a name bound twice is unknown.
    located: HashMap<String, Option<Located<'a>>>,
    pub open_mappings: Declarations,
}

impl<'a> Definitions<'a> {
    /// Modules are numbered in the order of `sources`.
    pub fn new(sources: &[(&'a SourceFile, &'a ParsedSource)]) -> Self {
        let mut modules: Vec<ModuleNames<'a>> = sources
            .par_iter()
            .map(|(file, parsed)| ModuleNames::new(parsed.module(), file))
            .collect();
        let mut located = HashMap::new();
        for (module, (file, parsed)) in sources.iter().enumerate() {
            // A function-local import must not replace a module import or an explicit
            // alias in the project index, particularly one marked as an open mapping.
            let names = &mut modules[module];
            names.imported.extend(direct_import_bindings(
                parsed.module(),
                &file.module,
                file.is_package,
            ));
            for statement in &parsed.module().body {
                let Some((name, definition)) = definition(statement, names) else {
                    continue;
                };
                if matches!(definition, Definition::Value(_))
                    && !matches!(statement, Stmt::Assign(_))
                {
                    names.imported.remove(name);
                }
                located
                    .entry(format!("{}.{name}", file.module))
                    .and_modify(|known| *known = None)
                    .or_insert(Some(Located { module, definition }));
            }
        }
        let imports = ProjectImports::of(&modules);
        let mut definitions = Self {
            modules,
            imports,
            located,
            open_mappings: Declarations::default(),
        };
        definitions.open_mappings = Declarations::read(&definitions, sources);
        definitions
    }

    /// Where the name `expression` uses in `module` is defined, inside the project or not.
    ///
    /// A name the module neither imports nor binds is a builtin.
    pub fn qualified(&self, module: usize, expression: &Expr) -> Option<String> {
        let names = &self.modules[module];
        if let Some(name) = names.qualify(expression) {
            return Some(self.imports.canonical(&name));
        }
        let Expr::Name(node) = without_subscript(expression) else {
            return None;
        };
        let own = format!("{}.{}", names.module, node.id);
        Some(if self.located.contains_key(&own) {
            own
        } else {
            format!("builtins.{}", node.id)
        })
    }

    /// Where the attribute chain `expression` ends, such as the enum member in
    /// `Kind.STARTED`, following each step through the modules that pass it on.
    ///
    /// `None` when the chain does not start at a name the module imports or defines.
    pub fn attribute_path(&self, module: usize, expression: &Expr) -> Option<String> {
        match expression {
            Expr::Name(_) => self
                .qualified(module, expression)
                .filter(|name| !name.starts_with("builtins.")),
            Expr::Attribute(node) => {
                let owner = self.attribute_path(module, &node.value)?;
                Some(self.imports.canonical(&format!("{owner}.{}", node.attr)))
            }
            _ => None,
        }
    }

    pub fn get(&self, canonical: &str) -> Option<Located<'a>> {
        self.located.get(canonical).copied().flatten()
    }

    /// Whether `annotation` is a dictionary type that names no fields: a mapping, `Any` or
    /// `object`, also as one member of a union or behind a project alias.
    pub fn is_mapping(&self, module: usize, annotation: &Expr) -> bool {
        self.mapping(module, annotation, 0)
    }

    fn mapping(&self, module: usize, annotation: &Expr, depth: usize) -> bool {
        if depth > MAX_HOPS {
            return false;
        }
        match annotation {
            Expr::StringLiteral(text) => parse_eval(text.value.to_str())
                .is_some_and(|parsed| self.mapping(module, parsed.expr(), depth + 1)),
            Expr::BinOp(union) => {
                self.mapping(module, &union.left, depth + 1)
                    || self.mapping(module, &union.right, depth + 1)
            }
            Expr::Subscript(item) if self.is_one_of(module, annotation, &UNIONS) => {
                arguments(&item.slice)
                    .iter()
                    .any(|member| self.mapping(module, member, depth + 1))
            }
            _ => {
                self.is_one_of(module, annotation, &MAPPINGS)
                    || self.is_one_of(module, annotation, &UNTYPED_VALUES)
                    || self
                        .alias(module, annotation)
                        .is_some_and(|(owner, value)| self.mapping(owner, value, depth + 1))
            }
        }
    }

    /// Whether `annotation` holds a string-keyed dictionary of `Any` or `object`, also inside
    /// another type or behind a project alias. A bare `dict` holds `Any`.
    pub fn untyped_mapping(&self, module: usize, annotation: &Expr) -> Option<UntypedMapping> {
        self.untyped(module, annotation, MappingSite::Annotation, 0)
    }

    /// Does the mapping describe the returned value itself? A declaration about the
    /// type does not change the shape of the expression that produced this value.
    pub fn outer_mapping(&self, module: usize, annotation: &Expr) -> Option<UntypedMapping> {
        self.untyped(module, annotation, MappingSite::Outer, 0)
    }

    fn untyped(
        &self,
        module: usize,
        annotation: &Expr,
        site: MappingSite,
        depth: usize,
    ) -> Option<UntypedMapping> {
        if depth > MAX_HOPS {
            return None;
        }
        let nested = |member: &Expr| self.untyped(module, member, site, depth + 1);
        match annotation {
            Expr::StringLiteral(text) => {
                let parsed = parse_eval(text.value.to_str())?;
                nested(parsed.expr())
            }
            Expr::BinOp(union) => nested(&union.left).or_else(|| nested(&union.right)),
            Expr::Subscript(item) if !self.is_one_of(module, annotation, &OPAQUE) => {
                if let Some(value) = self.mapping_value(module, annotation) {
                    return Some(UntypedMapping {
                        alias: false,
                        value,
                    });
                }
                let members = arguments(&item.slice);
                if self.is_one_of(module, annotation, &QUALIFIERS) {
                    return nested(members.first()?);
                }
                if site == MappingSite::Outer && !self.is_one_of(module, annotation, &UNIONS) {
                    return None;
                }
                members.iter().find_map(nested)
            }
            Expr::Name(_) | Expr::Attribute(_) => {
                if self.is_one_of(module, annotation, &MAPPINGS) {
                    return Some(UntypedMapping {
                        alias: false,
                        value: MappingValue::Any,
                    });
                }
                let (owner, value) = self.alias(module, annotation)?;
                if site == MappingSite::Annotation
                    && self.open_mappings.contains(owner, value.start())
                {
                    return None;
                }
                self.untyped(owner, value, site, depth + 1)
                    .map(|mapping| UntypedMapping {
                        alias: true,
                        ..mapping
                    })
            }
            _ => None,
        }
    }

    /// The project classes that `annotation` maps plain `str` keys to, itself or as a member
    /// of a union.
    ///
    /// An alias of `str` or a `NewType` names the key, and an alias of the whole mapping names
    /// the mapping, so neither is looked through.
    pub fn string_keyed_classes(&self, module: usize, annotation: &Expr) -> BTreeSet<String> {
        let mut found = BTreeSet::new();
        self.string_keyed(module, annotation, 0, &mut found);
        found
    }

    fn string_keyed(
        &self,
        module: usize,
        annotation: &Expr,
        depth: usize,
        found: &mut BTreeSet<String>,
    ) {
        if depth > MAX_HOPS {
            return;
        }
        match annotation {
            Expr::StringLiteral(text) => {
                if let Some(parsed) = parse_eval(text.value.to_str()) {
                    self.string_keyed(module, parsed.expr(), depth + 1, found);
                }
            }
            Expr::BinOp(union) => {
                self.string_keyed(module, &union.left, depth + 1, found);
                self.string_keyed(module, &union.right, depth + 1, found);
            }
            Expr::Subscript(item) => {
                let members = arguments(&item.slice);
                if self.is_one_of(module, annotation, &UNIONS) {
                    for member in members {
                        self.string_keyed(module, member, depth + 1, found);
                    }
                } else if self.is_one_of(module, annotation, &QUALIFIERS) {
                    if let Some(declared) = members.first() {
                        self.string_keyed(module, declared, depth + 1, found);
                    }
                } else if self.is_one_of(module, annotation, &MAPPINGS)
                    && let [key, value] = members
                    && key.is_name_expr()
                    && self.is_one_of(module, key, &["builtins.str"])
                {
                    found.extend(self.project_class(module, value, 0));
                }
            }
            _ => {}
        }
    }

    /// The canonical names `annotation` consists of: its type, or each member of a union,
    /// also behind a project alias. Type arguments do not count.
    pub fn named_types(&self, module: usize, annotation: &Expr) -> BTreeSet<String> {
        let mut found = BTreeSet::new();
        self.collect_types(module, annotation, 0, &mut found);
        found
    }

    fn collect_types(
        &self,
        module: usize,
        annotation: &Expr,
        depth: usize,
        found: &mut BTreeSet<String>,
    ) {
        if depth > MAX_HOPS {
            return;
        }
        match annotation {
            Expr::StringLiteral(text) => {
                if let Some(parsed) = parse_eval(text.value.to_str()) {
                    self.collect_types(module, parsed.expr(), depth + 1, found);
                }
            }
            Expr::BinOp(union) => {
                self.collect_types(module, &union.left, depth + 1, found);
                self.collect_types(module, &union.right, depth + 1, found);
            }
            Expr::Subscript(item) if self.is_one_of(module, annotation, &UNIONS) => {
                for member in arguments(&item.slice) {
                    self.collect_types(module, member, depth + 1, found);
                }
            }
            _ => {
                if let Some((owner, value)) = self.alias(module, annotation) {
                    self.collect_types(owner, value, depth + 1, found);
                } else {
                    found.extend(self.qualified(module, annotation));
                }
            }
        }
    }

    /// The defining module and class for an annotation or constructor name.
    pub fn class_definition(
        &self,
        module: usize,
        expression: &Expr,
    ) -> Option<(usize, &'a StmtClassDef)> {
        let name = self.project_class(module, expression, 0)?;
        let located = self.get(&name)?;
        let Definition::Class(class) = located.definition else {
            return None;
        };
        Some((located.module, class))
    }

    /// The canonical name of the project class that `expression` names, also through an alias.
    fn project_class(&self, module: usize, expression: &Expr, depth: usize) -> Option<String> {
        if depth > MAX_HOPS {
            return None;
        }
        match expression {
            Expr::StringLiteral(text) => {
                let parsed = parse_eval(text.value.to_str())?;
                self.project_class(module, parsed.expr(), depth + 1)
            }
            Expr::Name(_) | Expr::Attribute(_) => {
                let name = self.qualified(module, expression)?;
                match self.get(&name)?.definition {
                    Definition::Class(_) => Some(name),
                    _ => {
                        let (owner, value) = self.alias(module, expression)?;
                        self.project_class(owner, value, depth + 1)
                    }
                }
            }
            _ => None,
        }
    }

    /// The type a project alias stands for and the module that writes it.
    fn alias(&self, module: usize, annotation: &Expr) -> Option<(usize, &'a Expr)> {
        if !matches!(annotation, Expr::Name(_) | Expr::Attribute(_)) {
            return None;
        }
        let located = self.get(&self.qualified(module, annotation)?)?;
        match located.definition {
            Definition::Value(value) => Some((located.module, value)),
            _ => None,
        }
    }

    fn is_open_key(&self, module: usize, key: &Expr) -> bool {
        self.is_one_of(module, key, &["builtins.str"])
            || self.is_one_of(module, key, &UNTYPED_VALUES)
    }

    fn mapping_value(&self, module: usize, annotation: &Expr) -> Option<MappingValue> {
        let Expr::Subscript(item) = annotation else {
            return None;
        };
        let [key, value] = arguments(&item.slice) else {
            return None;
        };
        if !self.is_one_of(module, annotation, &MAPPINGS) || !self.is_open_key(module, key) {
            return None;
        }
        self.untyped_value(module, value, 0)
    }

    fn untyped_value(&self, module: usize, value: &Expr, depth: usize) -> Option<MappingValue> {
        if depth > MAX_HOPS {
            return None;
        }
        let nested = |item: &Expr| self.untyped_value(module, item, depth + 1);
        match value {
            Expr::StringLiteral(text) => nested(parse_eval(text.value.to_str())?.expr()),
            Expr::BinOp(union) if union.op == ruff_python_ast::Operator::BitOr => {
                nested(&union.left).max(nested(&union.right))
            }
            Expr::Subscript(item) if self.is_one_of(module, value, &UNIONS) => {
                arguments(&item.slice).iter().filter_map(nested).max()
            }
            Expr::Subscript(item) if self.is_one_of(module, value, &QUALIFIERS) => {
                nested(arguments(&item.slice).first()?)
            }
            Expr::Name(_) | Expr::Attribute(_) => match self.qualified(module, value)?.as_str() {
                "builtins.object" => Some(MappingValue::Object),
                "typing.Any" | "typing_extensions.Any" => Some(MappingValue::Any),
                _ => None,
            },
            _ => None,
        }
    }

    pub fn is_one_of(&self, module: usize, expression: &Expr, names: &[&str]) -> bool {
        self.qualified(module, expression)
            .is_some_and(|name| names.contains(&name.as_str()))
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum MappingSite {
    Annotation,
    Outer,
}

/// Any in a union still permits unchecked operations.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum MappingValue {
    Object,
    Any,
}

pub struct UntypedMapping {
    pub alias: bool,
    pub value: MappingValue,
}

/// The type arguments of a subscript.
fn arguments(slice: &Expr) -> &[Expr] {
    match slice {
        Expr::Tuple(tuple) => &tuple.elts,
        single => std::slice::from_ref(single),
    }
}

fn without_subscript(expression: &Expr) -> &Expr {
    match expression {
        Expr::Subscript(item) => &item.value,
        Expr::Call(call) => &call.func,
        other => other,
    }
}

fn definition<'a>(
    statement: &'a Stmt,
    names: &ModuleNames<'_>,
) -> Option<(&'a str, Definition<'a>)> {
    match statement {
        Stmt::FunctionDef(node) => {
            let overload = node.decorator_list.iter().any(|decorator| {
                names
                    .qualify(&decorator.expression)
                    .is_some_and(|name| OVERLOADS.contains(&name.as_str()))
            });
            (!overload).then_some((node.name.as_str(), Definition::Function(node)))
        }
        Stmt::ClassDef(node) => Some((node.name.as_str(), Definition::Class(node))),
        Stmt::TypeAlias(node) => Some((
            node.name.as_name_expr()?.id.as_str(),
            Definition::Value(&node.value),
        )),
        Stmt::Assign(node) => {
            let [Expr::Name(target)] = node.targets.as_slice() else {
                return None;
            };
            Some((target.id.as_str(), Definition::Value(&node.value)))
        }
        Stmt::AnnAssign(node) => {
            let target = node.target.as_name_expr()?;
            let alias = names
                .qualify(&node.annotation)
                .is_some_and(|name| TYPE_ALIASES.contains(&name.as_str()));
            let definition = if alias {
                Definition::Value(node.value.as_deref()?)
            } else {
                Definition::Constant(&node.annotation)
            };
            Some((target.id.as_str(), definition))
        }
        _ => None,
    }
}
