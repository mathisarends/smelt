//! Resolve stored values without inferring an instance type from a field
//! name alone. An external descriptor is only a reason to withhold a fix.
use super::{Bound, Instance};
use crate::checker::analysis::bindings::dotted_tail;
use crate::checker::analysis::definitions::{Definition, Definitions};
use crate::checker::analysis::instances;
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef};

#[derive(Clone, Copy)]
pub(super) struct Target<'a> {
    pub module: usize,
    pub class: &'a StmtClassDef,
    pub uncertain: bool,
}

impl<'a> Target<'a> {
    pub fn known((module, class): (usize, &'a StmtClassDef)) -> Self {
        Self {
            module,
            class,
            uncertain: false,
        }
    }

    pub fn member(
        self,
        definitions: &Definitions<'a>,
        name: &str,
        called: bool,
    ) -> Option<Instance<'a>> {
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
                        result = annotated(definitions, module, annotation);
                    }
                }
                Stmt::FunctionDef(method) if method.name.as_str() == "__init__" => {
                    let Some(receiver) = method.parameters.iter_non_variadic_params().next() else {
                        continue;
                    };
                    for statement in &method.body {
                        if let Some(Expr::Attribute(target)) = binding_target(statement)
                            && target.attr.as_str() == name
                            && matches!(target.value.as_ref(), Expr::Name(owner) if owner.id.as_str() == receiver.parameter.name.as_str())
                        {
                            result = binding_value(statement, definitions, module, Some(method))
                                .and_then(|value| invoked(value, called, definitions));
                        }
                    }
                }
                _ => {
                    if let Some(Expr::Name(target)) = binding_target(stmt)
                        && target.id.as_str() == name
                    {
                        result = binding_value(stmt, definitions, module, None)
                            .and_then(|value| invoked(value, called, definitions));
                    }
                }
            }
        }
        // Uncertainty follows the whole access, including fields of a descriptor result.
        match result? {
            Bound::Instance(mut target) if self.uncertain => {
                target.uncertain = true;
                Some(Bound::Instance(target))
            }
            value => Some(value),
        }
    }
}

fn binding_target(statement: &Stmt) -> Option<&Expr> {
    match statement {
        Stmt::AnnAssign(node) => Some(&node.target),
        Stmt::Assign(node) if let [target] = node.targets.as_slice() => Some(target),
        _ => None,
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
    annotated(definitions, target.module, method.returns.as_deref()?)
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
            let value = node.value.as_ref();
            if let Some(method) = constructor
                && let Expr::Name(name) = value
            {
                let argument = method
                    .parameters
                    .iter_non_variadic_params()
                    .find(|p| p.parameter.name.as_str() == name.id.as_str())?;
                return annotated(definitions, module, argument.parameter.annotation()?);
            }
            if constructor.is_none()
                && let Expr::Call(call) = value
                && let [factory] = call.arguments.args.as_ref()
                && let Some((owner, class)) = definitions.class_definition(module, factory)
            {
                return Some(Bound::Instance(Target {
                    module: owner,
                    class,
                    uncertain: true,
                }));
            }
            constructed(definitions, module, value)
        }
        _ => None,
    }
}

pub(super) fn annotated<'a>(
    definitions: &Definitions<'a>,
    module: usize,
    annotation: &Expr,
) -> Option<Instance<'a>> {
    instances::annotated(definitions, module, annotation, |ty| {
        definitions.class_definition(module, ty).map(Target::known)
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
            .map(Target::known)
    };
    match expr {
        Expr::DictComp(comp) => class(&comp.value).map(Bound::Mapping),
        Expr::ListComp(comp) => class(&comp.elt).map(Bound::Sequence),
        Expr::Call(call) => {
            if let Some(target) = class(expr) {
                return Some(Bound::Instance(target));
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
}
