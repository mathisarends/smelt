//! Calls that unpack a mapping into a project callee whose parameters are all declared.
mod contracts;
mod scopes;

use super::Reported;
use crate::checker::analysis::bindings::{BindingCounts, Coverage, dotted_name, root_name};
use crate::checker::analysis::definitions::{Definition, Definitions, MAX_HOPS};
use crate::checker::analysis::nodes::parse_eval;
use crate::checker::project_rules::Plan;
use crate::checker::source::ParsedSource;
use contracts::{Callee, Contract, Contracts};
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::Ranged;
use scopes::{Receiver, Scope};
use serde_json::json;
use std::cell::RefCell;

const RECORD_DUMPS: [&str; 3] = ["dataclasses.asdict", "attrs.asdict", "builtins.vars"];
const RECORD_DUMP_METHODS: [&str; 2] = ["model_dump", "_asdict"];

pub(super) fn hidden_keywords(
    definitions: &Definitions<'_>,
    module: usize,
    parsed: &ParsedSource,
    plans: &[Plan],
) -> Vec<Reported> {
    visited(definitions, module, parsed, plans).found
}

/// The project types that name the keys of a mapping this module unpacks into a declared
/// project callee, so that the rule accepts the call.
pub(in crate::checker::rules) fn keyed_types(
    definitions: &Definitions<'_>,
    module: usize,
    parsed: &ParsedSource,
    plans: &[Plan],
) -> Vec<String> {
    visited(definitions, module, parsed, plans)
        .keyed
        .into_inner()
}

fn visited<'a, 'd>(
    definitions: &'d Definitions<'a>,
    module: usize,
    parsed: &'a ParsedSource,
    plans: &'d [Plan],
) -> Calls<'a, 'd> {
    let mut calls = Calls {
        plans,
        definitions,
        contracts: Contracts { definitions },
        module,
        bindings: BindingCounts::new(parsed.module(), Coverage::Full),
        scopes: Vec::new(),
        classes: Vec::new(),
        found: Vec::new(),
        keyed: RefCell::new(Vec::new()),
    };
    calls.visit_body(&parsed.module().body);
    calls
}

struct Calls<'a, 'd> {
    plans: &'d [Plan],
    definitions: &'d Definitions<'a>,
    contracts: Contracts<'a, 'd>,
    module: usize,
    bindings: BindingCounts<'a>,
    scopes: Vec<Scope<'a>>,
    classes: Vec<&'a StmtClassDef>,
    found: Vec<Reported>,
    /// The types whose keys made an unpacked mapping acceptable.
    keyed: RefCell<Vec<String>>,
}

impl<'a> Visitor<'a> for Calls<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(node) => {
                for decorator in &node.decorator_list {
                    self.visit_decorator(decorator);
                }
                let method = self.classes.last().is_some_and(|class| {
                    class.body.iter().any(|item| std::ptr::eq(item, statement))
                });
                let receiver = method.then(|| self.receiver_kind(node)).flatten();
                self.scopes.push(Scope::new(statement, node, receiver));
                self.visit_parameters(&node.parameters);
                self.visit_body(&node.body);
                self.scopes.pop();
            }
            Stmt::ClassDef(node) => {
                self.classes.push(node);
                visitor::walk_stmt(self, statement);
                self.classes.pop();
            }
            _ => visitor::walk_stmt(self, statement),
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression {
            self.check(call);
        }
        visitor::walk_expr(self, expression);
    }
}

impl<'a> Calls<'a, '_> {
    fn check(&mut self, call: &'a ExprCall) {
        if call.arguments.keywords.iter().all(|kw| kw.arg.is_some()) {
            return;
        }
        let Some(callee) = self.callee(&call.func) else {
            return;
        };
        for keyword in &call.arguments.keywords {
            if keyword.arg.is_some() {
                continue;
            }
            let dump = self.is_record_dump(&keyword.value);
            let model = match callee.contract {
                Contract::Declared { model } => model,
                // The fields of a record are known even where the class's own are not.
                Contract::Unknown if dump && callee.class => false,
                Contract::Open | Contract::Unknown => continue,
            };
            if !dump && self.names_its_keys(&keyword.value, 0) {
                continue;
            }
            let name = callee.name.as_str();
            let argument = written(&keyword.value);
            let hint = if dump {
                "Pass each field by keyword, or give the callee the record itself as one parameter."
                    .to_owned()
            } else if model {
                format!(
                    "Pass each field by keyword. Validate raw data with {name}.model_validate(...)."
                )
            } else {
                "Pass each argument by keyword. Where callers choose the arguments, name them in a TypedDict and annotate the mapping with it, or a ** parameter with Unpack[...].".to_owned()
            };
            self.found.push(Reported {
                start: keyword.start(),
                message: format!(
                    "**{} hides which declared parameters of {name} this call passes",
                    argument.as_deref().unwrap_or("...")
                ),
                expected: json!({
                    "callee": name,
                    "argument": argument,
                    "record_dump": dump,
                }),
                hint,
            });
        }
    }

    fn receiver_kind(&self, node: &StmtFunctionDef) -> Option<Receiver> {
        let decorated = |name: &str| {
            node.decorator_list.iter().any(|item| {
                self.definitions
                    .is_one_of(self.module, &item.expression, &[name])
            })
        };
        if decorated("builtins.staticmethod") {
            None
        } else if decorated("builtins.classmethod") {
            Some(Receiver::Class)
        } else {
            Some(Receiver::Instance)
        }
    }

    /// The kind of receiver `expression` is, if it names the one of an enclosing method.
    fn receiver(&self, expression: &Expr) -> Option<Receiver> {
        let name = expression.as_name_expr()?.id.as_str();
        self.scopes.iter().rev().find_map(|scope| {
            let (receiver, kind) = scope.receiver?;
            (receiver == name).then_some(kind)
        })
    }

    /// The project class an annotation names, also inside a declared annotation wrapper.
    fn annotated_class(&self, annotation: &Expr) -> Option<(usize, &'a StmtClassDef)> {
        let resolve = |expr: &Expr| {
            if self.bindings.get("*") != 0 || self.bindings.get(root_name(expr)?) != 1 {
                return None;
            }
            dotted_name(expr)?;
            self.definitions.qualified(self.module, expr)
        };
        let class = match annotation {
            Expr::Subscript(item)
                if {
                    let wrapper = resolve(&item.value)?;
                    self.plans
                        .iter()
                        .filter_map(|plan| plan.pack.as_ref())
                        .any(|pack| pack.annotation_wrappers.contains(&wrapper))
                } =>
            {
                &item.slice
            }
            other => other,
        };
        self.located_class(&resolve(class)?)
    }

    fn located_class(&self, qualified: &str) -> Option<(usize, &'a StmtClassDef)> {
        let located = self.definitions.get(qualified)?;
        match located.definition {
            Definition::Class(node) => Some((located.module, node)),
            _ => None,
        }
    }

    /// The project class whose method `owner.method()` calls: `owner` is a variable of that
    /// class, a new instance or the class itself.
    fn owner_class(&self, owner: &Expr, depth: usize) -> Option<(usize, &'a StmtClassDef)> {
        if depth > MAX_HOPS {
            return None;
        }
        if self.receiver(owner).is_some() {
            return Some((self.module, self.classes.last()?));
        }
        if let Expr::Name(name) = owner {
            for scope in self.scopes.iter().rev() {
                if let Some(annotation) = scope.annotation(&name.id) {
                    return self.annotated_class(annotation);
                }
                // Only a call creates an instance; `Alias = Stroke` is not followed.
                if let Some(value) = scope.value(&name.id)
                    && value.is_call_expr()
                {
                    return self.owner_class(value, depth + 1);
                }
                if scope.binds(&name.id) {
                    return None;
                }
            }
        }
        let named = match owner {
            Expr::Call(call) => call.func.as_ref(),
            other => other,
        };
        dotted_name(named)?;
        let root = root_name(named)?;
        if self.scopes.iter().any(|scope| scope.binds(root)) {
            return None;
        }
        self.located_class(&self.definitions.qualified(self.module, named)?)
    }

    /// The project function, method or class that `function` names.
    fn callee(&self, function: &Expr) -> Option<Callee> {
        if self.receiver(function) == Some(Receiver::Class) {
            return Some(self.contracts.class(self.module, self.classes.last()?));
        }
        if let Expr::Attribute(attribute) = function
            && self.receiver(&attribute.value).is_some()
        {
            return self
                .contracts
                .method(self.module, self.classes.last()?, &attribute.attr);
        }
        if let Expr::Attribute(attr) = function
            && let Expr::Name(name) = attr.value.as_ref()
            && let Some(annotation) = self
                .scopes
                .last()
                .and_then(|scope| scope.parameter_type(&name.id))
        {
            let (module, class) = self.annotated_class(annotation)?;
            return self.contracts.method(module, class, &attr.attr);
        }
        let mut root = function;
        while let Expr::Attribute(attribute) = root {
            root = &attribute.value;
        }
        let root = root.as_name_expr()?.id.as_str();
        if self.scopes.iter().any(|scope| scope.binds(root)) {
            return None;
        }
        let qualified = self.definitions.qualified(self.module, function)?;
        if let Some(located) = self.definitions.get(&qualified) {
            return match located.definition {
                Definition::Function(node) => Some(self.contracts.function(located.module, node)),
                Definition::Class(node) => Some(self.contracts.class(located.module, node)),
                Definition::Value(_) | Definition::Constant(_) => None,
            };
        }
        let owner = &function.as_attribute_expr()?;
        let class = self
            .definitions
            .get(&self.definitions.qualified(self.module, &owner.value)?)?;
        match class.definition {
            Definition::Class(node) => self.contracts.method(class.module, node, &owner.attr),
            _ => None,
        }
    }

    fn is_record_dump(&self, value: &Expr) -> bool {
        let Expr::Call(call) = value else {
            return false;
        };
        match call.func.as_ref() {
            Expr::Attribute(node) if RECORD_DUMP_METHODS.contains(&node.attr.as_str()) => true,
            function => self
                .definitions
                .is_one_of(self.module, function, &RECORD_DUMPS),
        }
    }

    /// Whether the type of an unpacked value names its keys, so that a type checker compares
    /// them with the callee. An annotation that is no mapping counts as one that does.
    fn names_its_keys(&self, value: &Expr, depth: usize) -> bool {
        if depth > MAX_HOPS {
            return true;
        }
        match value {
            Expr::Name(node) => self.variable_names_its_keys(value, &node.id, depth),
            Expr::Await(node) => self.names_its_keys(&node.value, depth + 1),
            Expr::BoolOp(node) => node
                .values
                .iter()
                .any(|part| self.names_its_keys(part, depth + 1)),
            Expr::If(node) => {
                self.names_its_keys(&node.body, depth + 1)
                    || self.names_its_keys(&node.orelse, depth + 1)
            }
            // Literal keys are visible in the call, and some are no identifiers.
            Expr::Dict(dict) => {
                !dict.items.is_empty()
                    && dict
                        .items
                        .iter()
                        .all(|item| matches!(item.key, Some(Expr::StringLiteral(_))))
            }
            Expr::Attribute(node) if self.receiver(&node.value).is_some() => self
                .classes
                .last()
                .and_then(|class| field_annotation(class, &node.attr))
                .is_some_and(|annotation| self.is_named_type(self.module, annotation)),
            Expr::Call(call) => self.result_names_its_keys(&call.func),
            _ => false,
        }
    }

    fn variable_names_its_keys(&self, value: &Expr, name: &str, depth: usize) -> bool {
        for scope in self.scopes.iter().rev() {
            if let Some(parameter) = scope.keywords(name) {
                return self.contracts.names_keywords(self.module, parameter);
            }
            if let Some(annotation) = scope.annotation(name) {
                return self.is_named_type(self.module, annotation);
            }
            if let Some(assigned) = scope.value(name) {
                // A local dictionary is the hidden contract, however visible its keys are.
                return !assigned.is_dict_expr() && self.names_its_keys(assigned, depth + 1);
            }
            if scope.binds(name) {
                return false;
            }
        }
        self.definitions
            .qualified(self.module, value)
            .and_then(|qualified| self.definitions.get(&qualified))
            .is_some_and(|located| {
                matches!(located.definition, Definition::Constant(annotation)
                    if self.is_named_type(located.module, annotation))
            })
    }

    /// Whether a call returns a type that names its keys.
    fn result_names_its_keys(&self, function: &Expr) -> bool {
        if let Expr::Attribute(attribute) = function
            && let Some((module, class)) = self.owner_class(&attribute.value, 0)
        {
            return self
                .contracts
                .find_method(module, class, &attribute.attr)
                .is_some_and(|(module, node)| self.returns_named_type(module, node));
        }
        let Some(located) = self
            .definitions
            .qualified(self.module, function)
            .and_then(|name| self.definitions.get(&name))
        else {
            return false;
        };
        match located.definition {
            Definition::Function(node) => self.returns_named_type(located.module, node),
            Definition::Class(node) => {
                let typed_dict = self.contracts.is_typed_dict(located.module, node);
                if typed_dict {
                    self.keyed
                        .borrow_mut()
                        .extend(self.definitions.qualified(self.module, function));
                }
                typed_dict
            }
            Definition::Value(_) | Definition::Constant(_) => false,
        }
    }

    fn returns_named_type(&self, module: usize, node: &StmtFunctionDef) -> bool {
        node.returns
            .as_deref()
            .is_some_and(|returns| self.is_named_type(module, returns))
    }

    fn is_named_type(&self, module: usize, annotation: &Expr) -> bool {
        let named = !self.definitions.is_mapping(module, annotation);
        if named {
            self.record_types(module, annotation, 0);
        }
        named
    }

    /// Record the project types an annotation names, also inside a union or a string.
    fn record_types(&self, module: usize, annotation: &Expr, depth: usize) {
        if depth > MAX_HOPS {
            return;
        }
        match annotation {
            Expr::StringLiteral(text) => {
                if let Some(parsed) = parse_eval(text.value.to_str()) {
                    self.record_types(module, parsed.expr(), depth + 1);
                }
            }
            Expr::BinOp(union) => {
                self.record_types(module, &union.left, depth + 1);
                self.record_types(module, &union.right, depth + 1);
            }
            Expr::Subscript(item) => match item.slice.as_ref() {
                Expr::Tuple(members) => {
                    for member in &members.elts {
                        self.record_types(module, member, depth + 1);
                    }
                }
                member => self.record_types(module, member, depth + 1),
            },
            Expr::Name(_) | Expr::Attribute(_) => {
                self.keyed
                    .borrow_mut()
                    .extend(self.definitions.qualified(module, annotation));
            }
            _ => {}
        }
    }
}

fn field_annotation<'a>(class: &'a StmtClassDef, name: &str) -> Option<&'a Expr> {
    class.body.iter().find_map(|statement| {
        let Stmt::AnnAssign(node) = statement else {
            return None;
        };
        (node.target.as_name_expr()?.id.as_str() == name).then_some(node.annotation.as_ref())
    })
}

/// The unpacked expression as a message shows it, or `None` for one without a name.
fn written(value: &Expr) -> Option<String> {
    match value {
        Expr::Call(call) => dotted_name(&call.func).map(|name| format!("{name}()")),
        other => dotted_name(other),
    }
}
