//! Module-qualified reads and calls through stable lexical import bindings.
use super::bindings::root_name;
use super::namespace::resolve_relative;
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    Comprehension, ExceptHandler, Expr, ExprAttribute, ExprCall, ExprContext, Parameters, Pattern,
    Stmt, TypeParams,
};
use ruff_text_size::{Ranged, TextSize};
use std::collections::{HashMap, HashSet};
use std::rc::Rc;

/// `module.attribute` read through a stable import binding.
pub struct ModuleRead<'a> {
    pub node: &'a ExprAttribute,
    /// The dotted module the receiver is bound to.
    pub qualified: String,
}

/// The module-qualified reads of a module; reads on `ignored` lines are left out.
pub fn module_attributes<'a>(
    parsed: &'a ParsedSource,
    module: &str,
    is_package: bool,
    ignored: &HashSet<usize>,
) -> Vec<ModuleRead<'a>> {
    let mut reads = Vec::new();
    visit_accesses(parsed, Some((module, is_package)), ignored, |expr, env| {
        if let Expr::Attribute(node) = expr
            && node.ctx == ExprContext::Load
            && !ignored.contains(&parsed.text.line_at(usize::from(node.start())))
            && let Some(qualified) = qualified(&node.value, env)
            && !qualified.is_empty()
        {
            reads.push(ModuleRead { node, qualified });
        }
    });
    reads
}

/// Project rules follow absolute imports only. A relative import still hides
/// an outer binding of the same name.
pub fn imported_calls(parsed: &ParsedSource) -> Vec<(&ExprCall, String)> {
    let mut calls = Vec::new();
    let mut writes = HashSet::new();
    let shared = visit_accesses(parsed, None, &HashSet::new(), |expr, env| {
        let target = match expr {
            Expr::Call(call) => {
                if let Some(binding) = binding(&call.func, env)
                    && let Some(name) = qualified(&call.func, env)
                {
                    calls.push((binding.origin, call, name));
                }
                return;
            }
            Expr::Attribute(node) if node.ctx != ExprContext::Load => &node.value,
            Expr::Subscript(node) if node.ctx != ExprContext::Load => &node.value,
            _ => return,
        };
        if let Some(binding) = binding(target, env) {
            writes.insert(binding.origin);
        }
    });
    calls
        .into_iter()
        .filter(|(origin, _, _)| !writes.contains(origin) && !shared.contains(origin))
        .map(|(_, call, name)| (call, name))
        .collect()
}

fn visit_accesses<'a>(
    parsed: &'a ParsedSource,
    package: Option<(&str, bool)>,
    ignored: &HashSet<usize>,
    visit: impl FnMut(&'a Expr, &Env),
) -> HashSet<TextSize> {
    let mut accesses = Accesses {
        parsed,
        package,
        ignored,
        env: Rc::default(),
        closure: Rc::default(),
        in_class: false,
        globals: None,
        shared: HashSet::new(),
        visit,
    };
    accesses.scope(
        Body::Statements(&parsed.module().body),
        Rc::default(),
        HashSet::new(),
        false,
    );
    accesses.shared
}

// A write in a nested scope can affect earlier calls through the same import.
// The alias offset distinguishes independent imports with identical spelling.
#[derive(Clone)]
struct Binding {
    target: String,
    origin: TextSize,
}

type Env = HashMap<String, Binding>;

// Most functions bind parameters and locals without hiding any imports.
// Share the enclosing map until a binding actually changes.
fn unshadowed<'a>(outer: &Rc<Env>, bound: impl IntoIterator<Item = &'a String>) -> Rc<Env> {
    let mut env = Rc::clone(outer);
    for name in bound {
        if env.contains_key(name) {
            Rc::make_mut(&mut env).remove(name);
        }
    }
    env
}

fn binding<'a>(expr: &Expr, env: &'a Env) -> Option<&'a Binding> {
    env.get(root_name(expr)?)
}

#[derive(Clone, Copy)]
enum Body<'a> {
    Statements(&'a [Stmt]),
    Expression(&'a Expr),
}

struct Accesses<'a, 'c, F> {
    parsed: &'a ParsedSource,
    package: Option<(&'c str, bool)>,
    ignored: &'c HashSet<usize>,
    env: Rc<Env>,
    closure: Rc<Env>,
    in_class: bool,
    globals: Option<Rc<Env>>,
    shared: HashSet<TextSize>,
    visit: F,
}

impl<'a, F: FnMut(&'a Expr, &Env)> Accesses<'a, '_, F> {
    fn outer(&self) -> Rc<Env> {
        if self.in_class {
            Rc::clone(&self.closure)
        } else {
            Rc::clone(&self.env)
        }
    }

    fn scope(&mut self, body: Body<'a>, outer: Rc<Env>, bound: HashSet<String>, in_class: bool) {
        let mut bindings = Bindings {
            parsed: self.parsed,
            package: self.package,
            ignored: self.ignored,
            counts: HashMap::new(),
            imports: HashMap::new(),
            star: false,
        };
        for name in bound {
            *bindings.counts.entry(name).or_insert(0) += 1;
        }
        match body {
            Body::Statements(statements) => {
                for statement in statements {
                    bindings.visit_stmt(statement);
                }
            }
            Body::Expression(expression) => bindings.visit_expr(expression),
        }
        let env = bindings.resolve(&outer);
        if self.package.is_none() && self.globals.is_none() {
            self.globals = Some(Rc::clone(&env));
        }
        let previous_env = std::mem::replace(&mut self.env, env);
        let previous_closure = std::mem::replace(&mut self.closure, outer);
        let previous_class = std::mem::replace(&mut self.in_class, in_class);
        match body {
            Body::Statements(statements) => {
                for statement in statements {
                    self.visit_stmt(statement);
                }
            }
            Body::Expression(expression) => self.visit_expr(expression),
        }
        self.env = previous_env;
        self.closure = previous_closure;
        self.in_class = previous_class;
    }

    fn comprehension(&mut self, generators: &'a [Comprehension], elements: &[&'a Expr]) {
        let Some(first) = generators.first() else {
            return;
        };
        self.visit_expr(&first.iter);
        let mut bound = HashSet::new();
        for generator in generators {
            collect_names(&generator.target, &mut bound);
        }
        let env = unshadowed(&self.outer(), &bound);
        let previous = std::mem::replace(&mut self.env, env);
        for (index, generator) in generators.iter().enumerate() {
            if index > 0 {
                self.visit_expr(&generator.iter);
            }
            for condition in &generator.ifs {
                self.visit_expr(condition);
            }
        }
        for element in elements {
            self.visit_expr(element);
        }
        self.env = previous;
    }
}

impl<'a, F: FnMut(&'a Expr, &Env)> Visitor<'a> for Accesses<'a, '_, F> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::Global(node) => {
                if let Some(globals) = &self.globals {
                    self.shared.extend(node.names.iter().filter_map(|name| {
                        globals.get(name.as_str()).map(|binding| binding.origin)
                    }));
                }
            }
            Stmt::Nonlocal(node) => {
                self.shared.extend(node.names.iter().filter_map(|name| {
                    self.closure
                        .get(name.as_str())
                        .map(|binding| binding.origin)
                }));
            }
            Stmt::FunctionDef(node) => {
                for decorator in &node.decorator_list {
                    self.visit_expr(&decorator.expression);
                }
                self.visit_parameters(&node.parameters);
                if let Some(parameters) = &node.type_params {
                    self.visit_type_params(parameters);
                }
                if let Some(returns) = &node.returns {
                    self.visit_expr(returns);
                }
                let outer = self.outer();
                let mut bound = parameter_names(&node.parameters);
                bound.extend(type_parameter_names(node.type_params.as_deref()));
                self.scope(Body::Statements(&node.body), outer, bound, false);
            }
            Stmt::ClassDef(node) => {
                for decorator in &node.decorator_list {
                    self.visit_expr(&decorator.expression);
                }
                if let Some(arguments) = &node.arguments {
                    for base in &arguments.args {
                        self.visit_expr(base);
                    }
                    for keyword in &arguments.keywords {
                        self.visit_expr(&keyword.value);
                    }
                }
                let outer = self.outer();
                let bound = type_parameter_names(node.type_params.as_deref());
                self.scope(Body::Statements(&node.body), outer, bound, true);
            }
            other => visitor::walk_stmt(self, other),
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        (self.visit)(expression, &self.env);
        match expression {
            Expr::Lambda(node) => {
                if let Some(parameters) = &node.parameters {
                    self.visit_parameters(parameters);
                }
                let outer = self.outer();
                let bound = node
                    .parameters
                    .as_deref()
                    .map(parameter_names)
                    .unwrap_or_default();
                self.scope(Body::Expression(&node.body), outer, bound, false);
            }
            Expr::ListComp(node) => self.comprehension(&node.generators, &[&node.elt]),
            Expr::SetComp(node) => self.comprehension(&node.generators, &[&node.elt]),
            Expr::Generator(node) => self.comprehension(&node.generators, &[&node.elt]),
            Expr::DictComp(node) => {
                let mut elements: Vec<&Expr> = node.key.as_deref().into_iter().collect();
                elements.push(&node.value);
                self.comprehension(&node.generators, &elements);
            }
            other => visitor::walk_expr(self, other),
        }
    }
}

fn qualified(node: &Expr, env: &Env) -> Option<String> {
    match node {
        Expr::Name(name) => Some(env.get(name.id.as_str())?.target.clone()),
        Expr::Attribute(attribute) => {
            let base = qualified(&attribute.value, env)?;
            (!base.is_empty()).then(|| format!("{base}.{}", attribute.attr))
        }
        _ => None,
    }
}

fn parameter_names(parameters: &Parameters) -> HashSet<String> {
    parameters
        .iter()
        .map(|parameter| parameter.name().to_string())
        .collect()
}

fn type_parameter_names(parameters: Option<&TypeParams>) -> HashSet<String> {
    parameters
        .map(|parameters| {
            parameters
                .type_params
                .iter()
                .map(|parameter| parameter.name().to_string())
                .collect()
        })
        .unwrap_or_default()
}

fn collect_names(expression: &Expr, names: &mut HashSet<String>) {
    struct Names<'n> {
        names: &'n mut HashSet<String>,
    }
    impl<'a> Visitor<'a> for Names<'_> {
        fn visit_expr(&mut self, expression: &'a Expr) {
            if let Expr::Name(name) = expression {
                self.names.insert(name.id.to_string());
            }
            visitor::walk_expr(self, expression);
        }
    }
    Names { names }.visit_expr(expression);
}

/// The names one scope binds, and the imports among them.
struct Bindings<'a, 'c> {
    parsed: &'a ParsedSource,
    package: Option<(&'c str, bool)>,
    ignored: &'c HashSet<usize>,
    counts: HashMap<String, usize>,
    imports: Env,
    star: bool,
}

impl Bindings<'_, '_> {
    fn resolve(self, outer: &Rc<Env>) -> Rc<Env> {
        if self.star {
            return Rc::default();
        }
        let mut env = unshadowed(outer, self.counts.keys());
        for (name, value) in self.imports {
            if self.counts.get(&name) == Some(&1) {
                Rc::make_mut(&mut env).insert(name, value);
            }
        }
        env
    }

    fn count(&mut self, name: &str) {
        *self.counts.entry(name.to_owned()).or_insert(0) += 1;
    }

    fn ignored(&self, statement: &Stmt) -> bool {
        let line = self.parsed.text.line_at(usize::from(statement.start()));
        self.ignored.contains(&line)
    }
}

impl<'a> Visitor<'a> for Bindings<'_, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::Import(node) => {
                let ignored = self.ignored(statement);
                for alias in &node.names {
                    let name = alias.asname.as_ref().map_or_else(
                        || alias.name.split('.').next().unwrap_or_default(),
                        |name| name.as_str(),
                    );
                    self.count(name);
                    if !ignored {
                        let target = if alias.asname.is_some() {
                            alias.name.as_str()
                        } else {
                            name
                        };
                        self.imports.insert(
                            name.to_owned(),
                            Binding {
                                target: target.to_owned(),
                                origin: alias.start(),
                            },
                        );
                    }
                }
            }
            Stmt::ImportFrom(node) => {
                let ignored = self.ignored(statement) || (node.level > 0 && self.package.is_none());
                let (module, is_package) = self.package.unwrap_or_default();
                let base = resolve_relative(
                    module,
                    is_package,
                    node.level,
                    node.module.as_ref().map(|name| name.as_str()),
                );
                for alias in &node.names {
                    if alias.name.as_str() == "*" {
                        self.star = true;
                    }
                    let name = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    self.count(name);
                    if !ignored {
                        self.imports.insert(
                            name.to_owned(),
                            Binding {
                                target: format!("{base}.{}", alias.name),
                                origin: alias.start(),
                            },
                        );
                    }
                }
            }
            Stmt::FunctionDef(node) => {
                self.count(node.name.as_str());
                for decorator in &node.decorator_list {
                    self.visit_expr(&decorator.expression);
                }
                self.visit_parameters(&node.parameters);
                if let Some(returns) = &node.returns {
                    self.visit_expr(returns);
                }
            }
            Stmt::ClassDef(node) => {
                self.count(node.name.as_str());
                for decorator in &node.decorator_list {
                    self.visit_expr(&decorator.expression);
                }
                if let Some(arguments) = &node.arguments {
                    for base in &arguments.args {
                        self.visit_expr(base);
                    }
                    for keyword in &arguments.keywords {
                        self.visit_expr(&keyword.value);
                    }
                }
            }
            Stmt::Global(node) => {
                for name in &node.names {
                    self.count(name.as_str());
                }
            }
            Stmt::Nonlocal(node) => {
                for name in &node.names {
                    self.count(name.as_str());
                }
            }
            other => visitor::walk_stmt(self, other),
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Name(node) => {
                if matches!(node.ctx, ExprContext::Store | ExprContext::Del) {
                    self.count(node.id.as_str());
                }
            }
            Expr::Lambda(node) => {
                if let Some(parameters) = &node.parameters {
                    self.visit_parameters(parameters);
                }
            }
            other => visitor::walk_expr(self, other),
        }
    }

    fn visit_comprehension(&mut self, comprehension: &'a Comprehension) {
        self.visit_expr(&comprehension.iter);
        for condition in &comprehension.ifs {
            self.visit_expr(condition);
        }
    }

    fn visit_except_handler(&mut self, handler: &'a ExceptHandler) {
        let ExceptHandler::ExceptHandler(node) = handler;
        if let Some(name) = &node.name {
            self.count(name.as_str());
        }
        visitor::walk_except_handler(self, handler);
    }

    fn visit_pattern(&mut self, pattern: &'a Pattern) {
        match pattern {
            Pattern::MatchAs(node) => {
                if let Some(name) = &node.name {
                    self.count(name.as_str());
                }
                visitor::walk_pattern(self, pattern);
            }
            Pattern::MatchStar(node) => {
                if let Some(name) = &node.name {
                    self.count(name.as_str());
                }
            }
            Pattern::MatchMapping(node) => {
                if let Some(rest) = &node.rest {
                    self.count(rest.as_str());
                }
                visitor::walk_pattern(self, pattern);
            }
            other => visitor::walk_pattern(self, other),
        }
    }
}
