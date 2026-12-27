//! File-wide name binding counts, as the syntax analyses use them.
use super::namespace::{namespace_of, resolve_relative};
use super::nodes::{parse_eval, walk_statements};
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    Comprehension, ExceptHandler, Expr, ExprContext, ModModule, Parameter, Pattern, Stmt,
    StmtClassDef, StmtFunctionDef, TypeParam,
};
use std::borrow::Borrow;
use std::cell::OnceCell;
use std::collections::HashMap;
use std::hash::Hash;

const TYPING_MODULES: [&str; 2] = ["typing", "typing_extensions"];

pub type Names<'a> = HashMap<&'a str, String>;

/// Which constructs count as binding a name.
#[derive(Clone, Copy, PartialEq)]
pub enum Coverage {
    /// Everything `binding_counts` treats as a binding.
    Full,
    /// Only direct bindings: no type parameters, mapping rests or attribute writes.
    Direct,
}

pub struct BindingCounts<'a> {
    counts: HashMap<&'a str, usize>,
}

impl<'a> BindingCounts<'a> {
    pub fn new(module: &'a ModModule, coverage: Coverage) -> Self {
        let mut counter = Counter {
            counts: HashMap::new(),
            coverage,
            scope: Scope::All,
        };
        counter.visit_body(&module.body);
        Self {
            counts: counter.counts,
        }
    }

    /// `binding_counts(ast.Module(body=statements))`.
    pub fn of_statements(statements: impl IntoIterator<Item = &'a Stmt>) -> Self {
        Self::counted(statements, Coverage::Full)
    }

    /// Only the direct bindings in `statements`, so attribute writes leave their
    /// receiver unbound.
    pub fn direct_of_statements(statements: impl IntoIterator<Item = &'a Stmt>) -> Self {
        Self::counted(statements, Coverage::Direct)
    }

    /// Bindings of one function, including arguments and type parameters. A nested
    /// definition binds its name here, but owns its parameters and body.
    pub fn of_function(function: &'a StmtFunctionDef) -> Self {
        let parameters = function
            .parameters
            .iter()
            .map(|param| param.as_parameter().name.as_str());
        Self::local(&function.body, parameters, function.type_params.as_deref())
    }

    /// Include imports, exception aliases and loop targets from the class suite.
    pub fn class_namespace(class: &'a StmtClassDef) -> Self {
        Self::local(&class.body, [], class.type_params.as_deref())
    }

    fn local(
        body: &'a [Stmt],
        parameters: impl IntoIterator<Item = &'a str>,
        type_params: Option<&'a ruff_python_ast::TypeParams>,
    ) -> Self {
        let mut counter = Counter {
            counts: HashMap::new(),
            scope: Scope::Local,
            coverage: Coverage::Direct,
        };
        for name in parameters {
            counter.add(name);
        }
        if let Some(params) = type_params {
            for param in &params.type_params {
                counter.add(param.name().as_str());
            }
        }
        counter.visit_body(body);
        Self {
            counts: counter.counts,
        }
    }

    /// The methods, nested classes and assigned names in the body of `class`.
    ///
    /// Only code directly in that body reads them without a receiver. Each one also
    /// counts in `new`; a `global` declaration counts only there.
    pub fn of_class(class: &'a StmtClassDef) -> Self {
        let mut members = Members {
            counts: HashMap::new(),
        };
        members.visit_body(&class.body);
        Self {
            counts: members.counts,
        }
    }

    fn counted(statements: impl IntoIterator<Item = &'a Stmt>, coverage: Coverage) -> Self {
        let mut counter = Counter {
            counts: HashMap::new(),
            coverage,
            scope: Scope::All,
        };
        for statement in statements {
            counter.visit_stmt(statement);
        }
        Self {
            counts: counter.counts,
        }
    }

    pub fn get(&self, name: &str) -> usize {
        self.counts.get(name).copied().unwrap_or(0)
    }

    /// Every name bound at least once.
    pub fn names(&self) -> impl Iterator<Item = &'a str> + '_ {
        self.counts.keys().copied()
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Scope {
    All,
    Local,
    Module,
    Function,
}

struct Counter<'a> {
    scope: Scope,
    counts: HashMap<&'a str, usize>,
    coverage: Coverage,
}

impl<'a> Counter<'a> {
    fn add(&mut self, name: &'a str) {
        if self.scope != Scope::Function {
            self.shared(name);
        }
    }

    fn shared(&mut self, name: &'a str) {
        *self.counts.entry(name).or_insert(0) += 1;
    }
}

impl<'a> Visitor<'a> for Counter<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(node) if self.scope == Scope::Local => {
                self.add(node.name.as_str());
                for decorator in &node.decorator_list {
                    self.visit_decorator(decorator);
                }
                self.visit_parameters(&node.parameters);
                return;
            }
            Stmt::ClassDef(node) if self.scope == Scope::Local => {
                self.add(node.name.as_str());
                for decorator in &node.decorator_list {
                    self.visit_decorator(decorator);
                }
                if let Some(arguments) = &node.arguments {
                    self.visit_arguments(arguments);
                }
                return;
            }
            Stmt::FunctionDef(node) if self.scope == Scope::Module => {
                self.add(node.name.as_str());
                for decorator in &node.decorator_list {
                    self.visit_expr(&decorator.expression);
                }
                self.visit_parameters(&node.parameters);
                if let Some(returns) = &node.returns {
                    self.visit_expr(returns);
                }
                self.scope = Scope::Function;
                self.visit_body(&node.body);
                self.scope = Scope::Module;
                return;
            }
            Stmt::FunctionDef(node) => self.add(node.name.as_str()),
            Stmt::ClassDef(node) => self.add(node.name.as_str()),
            Stmt::Import(node) => {
                for alias in &node.names {
                    let name = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    self.add(name.split('.').next().unwrap_or(name));
                }
            }
            Stmt::ImportFrom(node) => {
                for alias in &node.names {
                    let name = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    self.add(name.split('.').next().unwrap_or(name));
                }
            }
            Stmt::Global(node) => {
                for name in &node.names {
                    self.shared(name.as_str());
                }
            }
            Stmt::Nonlocal(node) => {
                for name in &node.names {
                    self.add(name.as_str());
                }
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_except_handler(&mut self, handler: &'a ExceptHandler) {
        let ExceptHandler::ExceptHandler(node) = handler;
        if let Some(name) = &node.name {
            self.add(name.as_str());
        }
        visitor::walk_except_handler(self, handler);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Lambda(node) if self.scope == Scope::Local => {
                if let Some(parameters) = &node.parameters {
                    self.visit_parameters(parameters);
                }
                return;
            }
            Expr::Name(node) if node.ctx != ExprContext::Load => self.add(node.id.as_str()),
            Expr::Attribute(node)
                if self.coverage == Coverage::Full && node.ctx != ExprContext::Load =>
            {
                if let Some(root) = root_name(&node.value) {
                    self.shared(root);
                }
            }
            Expr::Subscript(node)
                if self.coverage == Coverage::Full && node.ctx != ExprContext::Load =>
            {
                if let Some(root) = root_name(&node.value) {
                    self.shared(root);
                }
            }
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }

    fn visit_comprehension(&mut self, comprehension: &'a Comprehension) {
        if self.scope != Scope::Local {
            return visitor::walk_comprehension(self, comprehension);
        }
        // A loop target belongs to the comprehension, a walrus to the function.
        self.visit_expr(&comprehension.iter);
        for condition in &comprehension.ifs {
            self.visit_expr(condition);
        }
    }

    fn visit_parameter(&mut self, parameter: &'a Parameter) {
        if self.scope != Scope::Module && self.scope != Scope::Local {
            self.add(parameter.name.as_str());
        }
        visitor::walk_parameter(self, parameter);
    }

    fn visit_type_param(&mut self, parameter: &'a TypeParam) {
        if self.coverage == Coverage::Full {
            self.add(parameter.name().as_str());
        }
        visitor::walk_type_param(self, parameter);
    }

    fn visit_pattern(&mut self, pattern: &'a Pattern) {
        match pattern {
            Pattern::MatchAs(node) => {
                if let Some(name) = &node.name {
                    self.add(name.as_str());
                }
            }
            Pattern::MatchStar(node) => {
                if let Some(name) = &node.name {
                    self.add(name.as_str());
                }
            }
            Pattern::MatchMapping(node)
                if self.coverage == Coverage::Full || self.scope == Scope::Local =>
            {
                if let Some(rest) = &node.rest {
                    self.add(rest.as_str());
                }
            }
            _ => {}
        }
        visitor::walk_pattern(self, pattern);
    }
}

/// Counts bindings in a class body without entering the scopes inside it.
struct Members<'a> {
    counts: HashMap<&'a str, usize>,
}

impl<'a> Visitor<'a> for Members<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        let name = match statement {
            Stmt::FunctionDef(node) => node.name.as_str(),
            Stmt::ClassDef(node) => node.name.as_str(),
            _ => return visitor::walk_stmt(self, statement),
        };
        *self.counts.entry(name).or_insert(0) += 1;
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Name(node) if node.ctx != ExprContext::Load => {
                *self.counts.entry(node.id.as_str()).or_insert(0) += 1;
            }
            Expr::Lambda(_)
            | Expr::ListComp(_)
            | Expr::SetComp(_)
            | Expr::DictComp(_)
            | Expr::Generator(_) => {}
            _ => visitor::walk_expr(self, expression),
        }
    }
}

/// The name at the root of an attribute or item chain.
pub fn root_name(expression: &Expr) -> Option<&str> {
    match expression {
        Expr::Name(node) => Some(node.id.as_str()),
        Expr::Attribute(node) => root_name(&node.value),
        Expr::Subscript(node) => root_name(&node.value),
        _ => None,
    }
}

/// The imported dotted name `expression` refers to, if it is known.
pub fn qualified_name<K>(expression: &Expr, bindings: &HashMap<K, String>) -> Option<String>
where
    K: Borrow<str> + Eq + Hash,
{
    match expression {
        Expr::Name(node) => bindings.get(node.id.as_str()).cloned(),
        Expr::Attribute(node) => {
            qualified_name(&node.value, bindings).map(|parent| format!("{parent}.{}", node.attr))
        }
        _ => None,
    }
}

/// A name or attribute chain as written.
pub fn dotted_name(expression: &Expr) -> Option<String> {
    match expression {
        Expr::Name(node) => Some(node.id.to_string()),
        Expr::Attribute(node) => {
            dotted_name(&node.value).map(|owner| format!("{owner}.{}", node.attr))
        }
        _ => None,
    }
}

/// The last segment of a name or attribute chain, or `""` for other expressions.
pub fn dotted_tail(expression: &Expr) -> String {
    let dotted = dotted_name(expression).unwrap_or_default();
    dotted.rsplit('.').next().unwrap_or_default().to_owned()
}

/// The outer type of a direct annotation, including a quoted one.
pub fn annotation_name<K>(annotation: &Expr, bindings: &HashMap<K, String>) -> Option<String>
where
    K: Borrow<str> + Eq + Hash,
{
    if let Expr::StringLiteral(node) = annotation {
        let parsed = parse_eval(node.value.to_str())?;
        return outer_name(parsed.expr(), bindings);
    }
    outer_name(annotation, bindings)
}

fn outer_name<K>(node: &Expr, bindings: &HashMap<K, String>) -> Option<String>
where
    K: Borrow<str> + Eq + Hash,
{
    match node {
        Expr::Subscript(item) => qualified_name(&item.value, bindings),
        other => qualified_name(other, bindings),
    }
}

/// File rules share one analysis of the current module. Only the set of
/// requested builtins varies by rule. Drop the facts when the file is done.
pub struct FileBindings<'a> {
    pub parsed: &'a ParsedSource,
    counts: OnceCell<BindingCounts<'a>>,
    imports: OnceCell<HashMap<String, String>>,
}

impl<'a> FileBindings<'a> {
    pub fn new(parsed: &'a ParsedSource) -> Self {
        Self {
            parsed,
            counts: OnceCell::new(),
            imports: OnceCell::new(),
        }
    }

    pub fn counts(&self) -> &BindingCounts<'a> {
        self.counts
            .get_or_init(|| BindingCounts::new(self.parsed.module(), Coverage::Full))
    }

    pub fn imports(&self) -> &HashMap<String, String> {
        self.imports.get_or_init(|| {
            unshadowed_imports(&self.parsed.text.text, self.parsed.module(), self.counts())
        })
    }

    /// Ignore function locals, but keep global declarations and writes through
    /// imported objects. Callers must also check bindings in the calling scope.
    pub fn module_imports(&self) -> HashMap<String, String> {
        let mut counter = Counter {
            counts: HashMap::new(),
            coverage: Coverage::Full,
            scope: Scope::Module,
        };
        let tree = self.parsed.module();
        counter.visit_body(&tree.body);
        let counts = BindingCounts {
            counts: counter.counts,
        };
        unshadowed_imports(&self.parsed.text.text, tree, &counts)
    }

    pub fn unshadowed(&self, builtins: &[&str]) -> HashMap<String, String> {
        with_builtins(self.imports().clone(), self.counts(), builtins)
    }
}

/// Module imports and requested builtins, skipping any name bound again in the file.
///
/// Wildcard imports are unknown; relative imports and re-exports are not resolved.
pub fn unshadowed_bindings(
    source: &str,
    module: &ModModule,
    builtin_names: &[&str],
) -> HashMap<String, String> {
    let counts = BindingCounts::new(module, Coverage::Full);
    let imports = unshadowed_imports(source, module, &counts);
    with_builtins(imports, &counts, builtin_names)
}

fn unshadowed_imports(
    source: &str,
    module: &ModModule,
    counts: &BindingCounts<'_>,
) -> HashMap<String, String> {
    if counts.get("*") > 0 {
        return HashMap::new();
    }
    let mut imported = namespace_of(source, module, "", false).imported;
    imported.retain(|name, _| counts.get(name) == 1);
    for statement in walk_statements(module) {
        if let Stmt::ImportFrom(node) = statement
            && node.level > 0
        {
            for alias in &node.names {
                imported.remove(alias.asname.as_ref().unwrap_or(&alias.name).as_str());
            }
        }
    }
    imported
}

fn with_builtins(
    mut bindings: HashMap<String, String>,
    counts: &BindingCounts<'_>,
    builtins: &[&str],
) -> HashMap<String, String> {
    if counts.get("*") == 0 {
        for &name in builtins {
            if counts.get(name) == 0 {
                bindings.insert(name.to_owned(), format!("builtins.{name}"));
            }
        }
    }
    bindings
}

/// Local name to imported name for every import in the file, in `ast.walk` order.
pub fn import_bindings<'a>(module: &'a ModModule, name: &str, is_package: bool) -> Names<'a> {
    imports_from(walk_statements(module), name, is_package)
}

/// Imports written directly in the module body, without conditional imports.
pub fn direct_import_bindings<'a>(
    module: &'a ModModule,
    name: &str,
    is_package: bool,
) -> Names<'a> {
    imports_from(module.body.iter(), name, is_package)
}

fn imports_from<'a>(
    statements: impl IntoIterator<Item = &'a Stmt>,
    name: &str,
    is_package: bool,
) -> Names<'a> {
    let mut bindings = Names::new();
    for statement in statements {
        match statement {
            Stmt::Import(node) => {
                for alias in &node.names {
                    if let Some(local) = &alias.asname {
                        bindings.insert(local.as_str(), alias.name.to_string());
                    } else {
                        let full = alias.name.as_str();
                        let top = full.split('.').next().unwrap_or(full);
                        bindings.entry(top).or_insert_with(|| top.to_owned());
                    }
                }
            }
            Stmt::ImportFrom(node) => {
                let base = resolve_relative(
                    name,
                    is_package,
                    node.level,
                    node.module.as_ref().map(|target| target.as_str()),
                );
                for alias in &node.names {
                    if alias.name.as_str() == "*" {
                        continue;
                    }
                    let qualified = if base.is_empty() {
                        alias.name.to_string()
                    } else {
                        format!("{base}.{}", alias.name)
                    };
                    let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    bindings.insert(local, qualified);
                }
            }
            _ => {}
        }
    }
    bindings
}

/// Direct, unshadowed imports of `typing` and `typing_extensions`.
pub fn typing_bindings(module: &ModModule) -> Names<'_> {
    let bound = BindingCounts::new(module, Coverage::Full);
    let mut bindings = Names::new();
    if bound.get("*") > 0 {
        return bindings;
    }
    for statement in &module.body {
        match statement {
            Stmt::Import(node) => {
                for alias in &node.names {
                    let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    if TYPING_MODULES.contains(&alias.name.as_str()) && bound.get(local) == 1 {
                        bindings.insert(local, alias.name.to_string());
                    }
                }
            }
            Stmt::ImportFrom(node) if node.level == 0 => {
                let Some(source) = node.module.as_ref().map(|name| name.as_str()) else {
                    continue;
                };
                if !TYPING_MODULES.contains(&source) {
                    continue;
                }
                for alias in &node.names {
                    let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    if bound.get(local) == 1 {
                        bindings.insert(local, format!("{source}.{}", alias.name));
                    }
                }
            }
            _ => {}
        }
    }
    bindings
}

/// The typing member `expression` names, such as `Literal`.
pub fn typing_name<'a>(expression: &'a Expr, bindings: &'a Names<'_>) -> Option<&'a str> {
    match expression {
        Expr::Name(node) => {
            let (module, name) = bindings.get(node.id.as_str())?.rsplit_once('.')?;
            TYPING_MODULES.contains(&module).then_some(name)
        }
        Expr::Attribute(node) => {
            let Expr::Name(owner) = node.value.as_ref() else {
                return None;
            };
            let module = bindings.get(owner.id.as_str())?;
            TYPING_MODULES
                .contains(&module.as_str())
                .then_some(node.attr.as_str())
        }
        _ => None,
    }
}
