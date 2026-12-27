//! Resolve stored values without inferring an instance type from a field
//! name alone. A type that only appears near a value is a reason to withhold a fix.
use super::Instance;
use crate::checker::analysis::bindings::dotted_tail;
use crate::checker::analysis::definitions::{Definition, Definitions, MAX_HOPS};
use crate::checker::analysis::instances::{self, Value};
use crate::checker::analysis::nodes::parse_eval;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::{Ranged, TextSize};

// An alias of a registry of a class: deeper chains no longer identify a record.
const MENTION_HOPS: usize = 3;
// Longer strings are texts, not quoted annotations.
const MAX_QUOTED_TYPE: usize = 120;
const SELF_TYPES: [&str; 2] = ["typing.Self", "typing_extensions.Self"];

pub(super) type ClassId = (usize, TextSize);

#[derive(Clone, Copy)]
pub(super) struct Target<'a> {
    pub module: usize,
    pub class: &'a StmtClassDef,
}

impl<'a> Target<'a> {
    pub fn new((module, class): (usize, &'a StmtClassDef)) -> Self {
        Self { module, class }
    }

    /// The module and class offset distinguish homonyms, including nested classes.
    pub fn id(self) -> ClassId {
        (self.module, self.class.start())
    }

    /// The class and its project bases, nearest first.
    pub fn lineage(self, definitions: &Definitions<'a>) -> Vec<Self> {
        let mut found = vec![self];
        let mut next = 0;
        while next < found.len() && found.len() < MAX_HOPS * 2 {
            let owner = found[next];
            next += 1;
            for base in owner.class.bases() {
                let base = match base {
                    Expr::Subscript(generic) => &generic.value,
                    other => other,
                };
                if let Some(parent) = definitions
                    .class_definition(owner.module, base)
                    .map(Self::new)
                    && found.iter().all(|known| known.id() != parent.id())
                {
                    found.push(parent);
                }
            }
        }
        found
    }

    /// Whether the class body itself declares a field or a property setter of this name.
    pub fn declares(self, name: &str) -> bool {
        self.class.body.iter().any(|stmt| match stmt {
            Stmt::AnnAssign(field) => is_name(&field.target, name),
            Stmt::FunctionDef(method) => {
                method.name.as_str() == name
                    && method.decorator_list.iter().any(|decorator| {
                        matches!(&decorator.expression, Expr::Attribute(attr)
                        if attr.attr.as_str() == "setter" && is_name(&attr.value, name))
                    })
            }
            _ => false,
        })
    }

    pub fn member(
        self,
        definitions: &Definitions<'a>,
        name: &str,
        called: bool,
    ) -> Option<Instance<'a>> {
        self.lineage(definitions)
            .into_iter()
            .find_map(|owner| owner.own_member(self, definitions, name, called))?
    }

    /// The outer option says whether this class supplies the member at all.
    fn own_member(
        self,
        receiver: Self,
        definitions: &Definitions<'a>,
        name: &str,
        called: bool,
    ) -> Option<Option<Instance<'a>>> {
        let module = self.module;
        let mut result = None;
        for stmt in &self.class.body {
            match stmt {
                Stmt::FunctionDef(method) if method.name.as_str() == name => {
                    let property = method.decorator_list.iter().any(|d| {
                        matches!(
                            dotted_tail(&d.expression).as_str(),
                            "property" | "cached_property"
                        )
                    });
                    if called != property
                        && let Some(annotation) = method.returns.as_deref()
                    {
                        result = Some(receiver.returned(definitions, module, annotation));
                    }
                }
                Stmt::FunctionDef(method) if method.name.as_str() == "__init__" => {
                    let Some(this) = first_parameter(method) else {
                        continue;
                    };
                    for statement in &method.body {
                        if let Some(target) = binding_target(statement)
                            && is_attribute(target, this, name)
                        {
                            result = Some(
                                binding_value(statement, definitions, module, Some(method))
                                    .and_then(|value| invoked(value, called, definitions)),
                            );
                        }
                    }
                }
                _ => {
                    if let Some(target) = binding_target(stmt)
                        && is_name(target, name)
                    {
                        result = Some(
                            binding_value(stmt, definitions, module, None)
                                .and_then(|value| invoked(value, called, definitions)),
                        );
                    }
                }
            }
        }
        result
    }

    /// `Self` names the class of the receiver, not the class that writes the annotation.
    fn returned(
        self,
        definitions: &Definitions<'a>,
        module: usize,
        annotation: &Expr,
    ) -> Option<Instance<'a>> {
        instances::annotated(definitions, module, annotation, |ty| {
            if definitions.is_one_of(module, ty, &SELF_TYPES) {
                return Some(self);
            }
            definitions.class_definition(module, ty).map(Self::new)
        })
    }

    /// Records mentioned by any declaration, assignment or result of a member.
    pub fn possible_member(
        self,
        definitions: &Definitions<'a>,
        name: &str,
        found: &mut Vec<Target<'a>>,
    ) {
        for owner in self.lineage(definitions) {
            for stmt in &owner.class.body {
                if let Stmt::FunctionDef(method) = stmt {
                    if method.name.as_str() == name {
                        if let Some(result) = &method.returns {
                            mentions(definitions, owner.module, result, None, found);
                        }
                    } else if let Some(this) = first_parameter(method) {
                        let mut stored = Stored {
                            this,
                            name,
                            values: Vec::new(),
                        };
                        stored.visit_body(&method.body);
                        for value in stored.values {
                            mentions(definitions, owner.module, value, Some(method), found);
                        }
                    }
                } else if binding_target(stmt).is_some_and(|target| is_name(target, name)) {
                    for value in binding_sources(stmt) {
                        mentions(definitions, owner.module, value, None, found);
                    }
                }
            }
        }
    }
}

/// The values and annotations a method binds one attribute of its instance to.
struct Stored<'a, 'b> {
    this: &'a str,
    name: &'b str,
    values: Vec<&'a Expr>,
}

impl<'a> Visitor<'a> for Stored<'a, '_> {
    fn visit_stmt(&mut self, node: &'a Stmt) {
        if binding_target(node).is_some_and(|target| is_attribute(target, self.this, self.name)) {
            self.values.extend(binding_sources(node));
        }
        visitor::walk_stmt(self, node);
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}

fn first_parameter(method: &StmtFunctionDef) -> Option<&str> {
    let first = method.parameters.iter_non_variadic_params().next()?;
    Some(first.parameter.name.as_str())
}

fn is_name(expr: &Expr, name: &str) -> bool {
    matches!(expr, Expr::Name(node) if node.id.as_str() == name)
}

fn is_attribute(expr: &Expr, receiver: &str, name: &str) -> bool {
    matches!(expr, Expr::Attribute(attr)
        if attr.attr.as_str() == name && is_name(&attr.value, receiver))
}

fn binding_target(statement: &Stmt) -> Option<&Expr> {
    match statement {
        Stmt::AnnAssign(node) => Some(&node.target),
        Stmt::Assign(node) if let [target] = node.targets.as_slice() => Some(target),
        _ => None,
    }
}

fn binding_sources(statement: &Stmt) -> Vec<&Expr> {
    match statement {
        Stmt::AnnAssign(node) => std::iter::once(node.annotation.as_ref())
            .chain(node.value.as_deref())
            .collect(),
        Stmt::Assign(node) => vec![&node.value],
        _ => Vec::new(),
    }
}

/// A typed dependency stored on self may itself be the factory. Read only
/// its declared __call__ result, never recursively invoke another field.
fn invoked<'a>(
    value: Instance<'a>,
    called: bool,
    definitions: &Definitions<'a>,
) -> Option<Instance<'a>> {
    if !called {
        return Some(value);
    }
    let target = value.instance()?;
    let method = target
        .class
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .find(|method| method.name.as_str() == "__call__")?;
    target.returned(definitions, target.module, method.returns.as_deref()?)
}

fn binding_value<'a>(
    statement: &'a Stmt,
    definitions: &Definitions<'a>,
    module: usize,
    constructor: Option<&'a StmtFunctionDef>,
) -> Option<Instance<'a>> {
    match statement {
        Stmt::AnnAssign(node) => annotated(definitions, module, &node.annotation),
        Stmt::Assign(node) => {
            if let Some(method) = constructor
                && let Expr::Name(name) = node.value.as_ref()
            {
                return annotated(definitions, module, parameter_type(method, &name.id)?);
            }
            constructed(definitions, module, &node.value)
        }
        _ => None,
    }
}

fn parameter_type<'a>(method: &'a StmtFunctionDef, name: &str) -> Option<&'a Expr> {
    method
        .parameters
        .iter_non_variadic_params()
        .find(|item| item.parameter.name.as_str() == name)?
        .parameter
        .annotation()
}

pub(super) fn annotated<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    annotation: &Expr,
) -> Option<Instance<'a>> {
    instances::annotated(definitions, module, annotation, |ty| {
        definitions.class_definition(module, ty).map(Target::new)
    })
}

pub(super) fn constructed<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    expr: &Expr,
) -> Option<Instance<'a>> {
    let class = |item: &Expr| {
        let Expr::Call(call) = item else { return None };
        definitions
            .class_definition(module, &call.func)
            .map(Target::new)
    };
    match expr {
        Expr::DictComp(comp) => class(&comp.value).map(Value::Mapping),
        Expr::ListComp(comp) => class(&comp.elt).map(Value::Sequence),
        Expr::Dict(dict) => common(dict.items.iter().map(|item| class(&item.value))),
        Expr::List(list) => common(list.elts.iter().map(class)),
        Expr::Call(call) => {
            if let Some(target) = class(expr) {
                return Some(Value::Instance(target));
            }
            let name = definitions.attribute_path(module, &call.func)?;
            let located = definitions.get(&name)?;
            let Definition::Function(function) = located.definition else {
                return None;
            };
            annotated(definitions, located.module, function.returns.as_deref()?)
        }
        _ => None,
    }
    .map(|value| match (value, expr) {
        (Value::Instance(target), Expr::Dict(_)) => Value::Mapping(target),
        (Value::Instance(target), Expr::List(_)) => Value::Sequence(target),
        (other, _) => other,
    })
}

/// The one class every value of a literal constructs.
fn common<'a>(mut values: impl Iterator<Item = Option<Target<'a>>>) -> Option<Instance<'a>> {
    let first = values.next()??;
    values
        .all(|value| value.is_some_and(|item| item.id() == first.id()))
        .then_some(Value::Instance(first))
}

/// The project classes an expression names, also through aliases, module constants and
/// declared results. `method` supplies the types of the parameters it reads.
pub(super) fn mentions<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    expr: &Expr,
    method: Option<&StmtFunctionDef>,
    found: &mut Vec<Target<'a>>,
) {
    Mentions {
        definitions,
        module,
        method,
        hops: MENTION_HOPS,
        found,
    }
    .visit_expr(expr);
}

struct Mentions<'a, 'b> {
    definitions: &'b Definitions<'a>,
    module: usize,
    method: Option<&'b StmtFunctionDef>,
    hops: usize,
    found: &'b mut Vec<Target<'a>>,
}

impl Mentions<'_, '_> {
    fn follow(&mut self, module: usize, expr: &Expr) {
        if self.hops == 0 {
            return;
        }
        Mentions {
            definitions: self.definitions,
            module,
            method: None,
            hops: self.hops - 1,
            found: &mut *self.found,
        }
        .visit_expr(expr);
    }
}

impl<'e> Visitor<'e> for Mentions<'_, '_> {
    fn visit_expr(&mut self, expr: &'e Expr) {
        match expr {
            Expr::Name(_) | Expr::Attribute(_) => {
                if let Expr::Name(name) = expr
                    && let Some(annotation) = self
                        .method
                        .and_then(|method| parameter_type(method, &name.id))
                {
                    return self.follow(self.module, annotation);
                }
                let located = self
                    .definitions
                    .attribute_path(self.module, expr)
                    .and_then(|name| self.definitions.get(&name));
                let Some(located) = located else {
                    return visitor::walk_expr(self, expr);
                };
                match located.definition {
                    Definition::Class(class) => {
                        self.found.push(Target::new((located.module, class)));
                    }
                    Definition::Function(function) => {
                        if let Some(result) = &function.returns {
                            self.follow(located.module, result);
                        }
                    }
                    Definition::Value(value) | Definition::Constant(value) => {
                        self.follow(located.module, value);
                    }
                }
            }
            Expr::StringLiteral(text) if text.value.len() <= MAX_QUOTED_TYPE => {
                if let Some(parsed) = parse_eval(text.value.to_str())
                    && !parsed.expr().is_string_literal_expr()
                {
                    self.follow(self.module, parsed.expr());
                }
            }
            Expr::Lambda(_) => {}
            _ => visitor::walk_expr(self, expr),
        }
    }
}
