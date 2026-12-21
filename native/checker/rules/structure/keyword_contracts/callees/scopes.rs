//! The names a function binds, as far as they decide what an unpacked argument is.
use crate::checker::analysis::bindings::BindingCounts;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Alias, Expr, Parameter, Stmt, StmtFunctionDef};
use std::collections::{HashMap, HashSet};

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Receiver {
    Instance,
    Class,
}

pub(super) struct Scope<'a> {
    /// The first parameter of a method, such as `self` or `cls`.
    pub receiver: Option<(&'a str, Receiver)>,
    stable_parameters: HashSet<&'a str>,
    keywords: Option<&'a Parameter>,
    annotations: HashMap<&'a str, &'a Expr>,
    /// The only value assigned to a local variable.
    values: HashMap<&'a str, &'a Expr>,
    bound: HashSet<&'a str>,
}

impl<'a> Scope<'a> {
    /// `statement` is the definition `node` belongs to.
    pub fn new(statement: &'a Stmt, node: &'a StmtFunctionDef, receiver: Option<Receiver>) -> Self {
        let parameters = &node.parameters;
        let positional = || parameters.posonlyargs.iter().chain(&parameters.args);
        let counts = BindingCounts::direct_of_statements([statement]);
        let mut locals = Locals::default();
        locals.visit_body(&node.body);
        let mut annotations: HashMap<&str, &Expr> = positional()
            .chain(&parameters.kwonlyargs)
            .filter_map(|item| {
                let annotation = item.parameter.annotation.as_deref()?;
                Some((item.parameter.name.as_str(), annotation))
            })
            .collect();
        let stable_parameters = annotations
            .keys()
            .copied()
            .filter(|name| counts.get(name) == 1)
            .collect();
        annotations.extend(locals.annotations);
        // A local import is followed like any other; the function's own name is bound outside.
        let bound = counts
            .names()
            .filter(|name| *name != node.name.as_str() && !locals.imports.contains(name))
            .collect();
        Self {
            receiver: positional()
                .next()
                .map(|first| first.parameter.name.as_str())
                .zip(receiver),
            stable_parameters,
            keywords: parameters.kwarg.as_deref(),
            annotations,
            values: locals
                .values
                .into_iter()
                .filter(|(name, _)| counts.get(name) == 1)
                .collect(),
            bound,
        }
    }

    pub fn binds(&self, name: &str) -> bool {
        self.bound.contains(name)
    }

    /// The ** parameter, if it has this name.
    pub fn keywords(&self, name: &str) -> Option<&'a Parameter> {
        self.keywords
            .filter(|parameter| parameter.name.as_str() == name)
    }

    pub fn parameter_type(&self, name: &str) -> Option<&'a Expr> {
        self.stable_parameters.get(name)?;
        self.annotation(name)
    }

    pub fn annotation(&self, name: &str) -> Option<&'a Expr> {
        self.annotations.get(name).copied()
    }

    pub fn value(&self, name: &str) -> Option<&'a Expr> {
        self.values.get(name).copied()
    }
}

/// The variables a function body declares, without those of nested definitions.
#[derive(Default)]
struct Locals<'a> {
    annotations: HashMap<&'a str, &'a Expr>,
    values: HashMap<&'a str, &'a Expr>,
    imports: HashSet<&'a str>,
}

impl<'a> Visitor<'a> for Locals<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
            Stmt::AnnAssign(node) => {
                if let Expr::Name(name) = node.target.as_ref() {
                    self.annotations.insert(name.id.as_str(), &node.annotation);
                }
            }
            Stmt::Assign(node) => {
                if let [Expr::Name(name)] = node.targets.as_slice() {
                    self.values.insert(name.id.as_str(), &node.value);
                }
            }
            Stmt::Import(node) => self.imports.extend(node.names.iter().map(local_name)),
            Stmt::ImportFrom(node) => self.imports.extend(node.names.iter().map(local_name)),
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}

fn local_name(alias: &Alias) -> &str {
    let name = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
    name.split('.').next().unwrap_or(name)
}
