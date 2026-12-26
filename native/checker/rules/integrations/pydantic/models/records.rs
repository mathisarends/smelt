//! Resolve annotations to the reviewed TypedDict declarations.
use super::Declaration;
use crate::checker::analysis::bindings::dotted_tail;
use crate::checker::analysis::definitions::{Definition, Definitions, MAX_HOPS};
use crate::checker::analysis::instances::{self, Value};
use crate::checker::analysis::nodes::{parse_eval, subscript_parts};
use crate::checker::analysis::records::TYPED_DICTS;
use crate::checker::rules::structure::StructureContext;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Operator, Stmt, StmtClassDef, StmtFunctionDef};
use std::collections::{HashMap, HashSet};

const PROTOCOLS: [&str; 2] = ["typing.Protocol", "typing_extensions.Protocol"];

/// The number of a reviewed declaration, or a collection of such records.
pub(super) type Record = Value<usize>;
pub(super) type Class<'a> = (usize, &'a StmtClassDef);

pub(super) struct Records<'a, 'b> {
    pub definitions: &'b Definitions<'a>,
    ids: HashMap<String, usize>,
}

impl<'a, 'b> Records<'a, 'b> {
    pub fn new(context: &'b StructureContext<'a>, candidates: &[Declaration<'a>]) -> Self {
        let ids = candidates
            .iter()
            .enumerate()
            .map(|(index, item)| {
                let module = &context.sources[item.source].0.module;
                (format!("{module}.{}", item.name), index)
            })
            .collect();
        Self {
            definitions: context.definitions(),
            ids,
        }
    }

    pub fn annotated(&self, module: usize, annotation: &Expr) -> Option<Record> {
        instances::annotated(self.definitions, module, annotation, |ty| {
            let name = self.definitions.attribute_path(module, ty)?;
            self.ids.get(&name).copied()
        })
    }

    /// The record a call to the declaration itself or to a typed function returns.
    pub fn returned(&self, module: usize, function: &Expr) -> Option<Record> {
        let name = self.definitions.attribute_path(module, function)?;
        if let Some(&id) = self.ids.get(&name) {
            return Some(Record::Instance(id));
        }
        let (owner, function) = self.function(module, function)?;
        self.annotated(owner, function.returns.as_deref()?)
    }

    pub fn function(&self, module: usize, function: &Expr) -> Option<(usize, &'a StmtFunctionDef)> {
        let name = self.definitions.attribute_path(module, function)?;
        let located = self.definitions.get(&name)?;
        match located.definition {
            Definition::Function(function) => Some((located.module, function)),
            _ => None,
        }
    }

    /// Declarations an annotation names at any depth, such as in `tuple[Step, int]`.
    pub fn mentioned(&self, module: usize, annotation: &Expr) -> Vec<usize> {
        let mut found = Vec::new();
        self.mentions(module, annotation, None, 0, &mut found);
        found
    }

    /// Follows the fields of other `TypedDict` classes, since one response holds them all.
    fn delivered(
        &self,
        module: usize,
        annotation: &Expr,
        seen: &mut HashSet<String>,
    ) -> Vec<usize> {
        let mut found = Vec::new();
        self.mentions(module, annotation, Some(seen), 0, &mut found);
        found
    }

    fn mentions(
        &self,
        module: usize,
        annotation: &Expr,
        nested: Option<&mut HashSet<String>>,
        hops: usize,
        found: &mut Vec<usize>,
    ) {
        if hops <= MAX_HOPS {
            Mentions {
                records: self,
                module,
                nested,
                hops,
                found,
            }
            .visit_expr(annotation);
        }
    }

    fn is_typed_dict(&self, module: usize, class: &StmtClassDef, hops: usize) -> bool {
        hops <= MAX_HOPS
            && class.bases().iter().any(|base| {
                self.definitions.is_one_of(module, base, &TYPED_DICTS)
                    || self
                        .definitions
                        .class_definition(module, base)
                        .is_some_and(|(owner, parent)| self.is_typed_dict(owner, parent, hops + 1))
            })
    }

    /// How many containers enclose the values of a type, counting the fewest of a union.
    pub fn layers(&self, module: usize, annotation: &Expr) -> usize {
        match instances::underlying(self.definitions, module, annotation) {
            Expr::BinOp(union) => self
                .layers(module, &union.left)
                .min(self.layers(module, &union.right)),
            Expr::Subscript(item) => {
                let items = subscript_parts(&item.slice);
                let inner = items.iter().map(|part| self.layers(module, part));
                if self
                    .definitions
                    .is_one_of(module, &item.value, &["typing.Union"])
                {
                    inner.min().unwrap_or(0)
                } else {
                    1 + inner.max().unwrap_or(0)
                }
            }
            _ => 0,
        }
    }

    pub fn is_protocol(&self, module: usize, class: &StmtClassDef) -> bool {
        class
            .bases()
            .iter()
            .any(|base| self.definitions.is_one_of(module, base, &PROTOCOLS))
    }

    /// Records a client supplies through the methods and attributes of a protocol.
    pub fn supplied(&self, module: usize, protocol: &StmtClassDef) -> Vec<usize> {
        let mut seen = HashSet::new();
        protocol
            .body
            .iter()
            .filter_map(|stmt| match stmt {
                Stmt::FunctionDef(method) => method.returns.as_deref(),
                Stmt::AnnAssign(field) => Some(field.annotation.as_ref()),
                _ => None,
            })
            .flat_map(|annotation| self.delivered(module, annotation, &mut seen))
            .collect()
    }

    /// The annotation of an attribute, or of a method result when `called`.
    pub fn member(&self, owner: Class<'a>, name: &str, called: bool) -> Option<(usize, &'a Expr)> {
        let mut pending = vec![owner];
        let mut next = 0;
        while let Some(&(module, class)) = pending.get(next) {
            next += 1;
            if let Some(annotation) = own_member(class, name, called) {
                return Some((module, annotation));
            }
            if next < MAX_HOPS {
                pending.extend(
                    class
                        .bases()
                        .iter()
                        .filter_map(|base| self.definitions.class_definition(module, base)),
                );
            }
        }
        None
    }

    /// Whether `annotation` itself is a mapping type, which a model does not satisfy.
    pub fn is_mapping(&self, module: usize, annotation: &Expr) -> bool {
        match annotation {
            Expr::BinOp(union) if union.op == Operator::BitOr => {
                self.is_mapping(module, &union.left) || self.is_mapping(module, &union.right)
            }
            _ => self.definitions.is_one_of(
                module,
                annotation,
                &[
                    "builtins.dict",
                    "typing.Dict",
                    "typing.Mapping",
                    "typing.MutableMapping",
                    "collections.abc.Mapping",
                    "collections.abc.MutableMapping",
                ],
            ),
        }
    }
}

fn own_member<'a>(class: &'a StmtClassDef, name: &str, called: bool) -> Option<&'a Expr> {
    let mut stored = None;
    for stmt in &class.body {
        match stmt {
            Stmt::AnnAssign(field)
                if !called
                    && matches!(field.target.as_ref(),
                        Expr::Name(target) if target.id.as_str() == name) =>
            {
                return Some(&field.annotation);
            }
            Stmt::FunctionDef(method) if method.name.as_str() == name => {
                let property = method.decorator_list.iter().any(|item| {
                    matches!(
                        dotted_tail(&item.expression).as_str(),
                        "property" | "cached_property"
                    )
                });
                return method.returns.as_deref().filter(|_| property != called);
            }
            Stmt::FunctionDef(method) if !called && stored.is_none() => {
                stored = stored_type(method, name);
            }
            _ => {}
        }
    }
    stored
}

/// The declared type of `self.name = parameter` or `self.name: Type = value`.
fn stored_type<'a>(method: &'a StmtFunctionDef, name: &str) -> Option<&'a Expr> {
    let mut parameters = method.parameters.iter_non_variadic_params();
    let receiver = parameters.next()?.parameter.name.as_str();
    let is_member = |target: &Expr| {
        matches!(target, Expr::Attribute(attr) if attr.attr.as_str() == name
            && matches!(attr.value.as_ref(), Expr::Name(owner) if owner.id.as_str() == receiver))
    };
    method.body.iter().find_map(|stmt| match stmt {
        Stmt::AnnAssign(node) if is_member(&node.target) => Some(node.annotation.as_ref()),
        Stmt::Assign(node) if node.targets.iter().any(is_member) => {
            let value = node.value.as_name_expr()?;
            method
                .parameters
                .iter_non_variadic_params()
                .find(|item| item.parameter.name.as_str() == value.id.as_str())?
                .parameter
                .annotation()
        }
        _ => None,
    })
}

struct Mentions<'a, 'b, 'c> {
    records: &'c Records<'a, 'b>,
    module: usize,
    /// The other `TypedDict` classes already opened, if their fields count.
    nested: Option<&'c mut HashSet<String>>,
    hops: usize,
    found: &'c mut Vec<usize>,
}

impl Mentions<'_, '_, '_> {
    fn follow(&mut self, module: usize, annotation: &Expr) {
        self.records.mentions(
            module,
            annotation,
            self.nested.as_deref_mut(),
            self.hops + 1,
            self.found,
        );
    }
}

impl<'e> Visitor<'e> for Mentions<'_, '_, '_> {
    fn visit_expr(&mut self, expr: &'e Expr) {
        match expr {
            Expr::StringLiteral(text) => {
                if let Some(parsed) = parse_eval(text.value.to_str()) {
                    self.follow(self.module, parsed.expr());
                }
            }
            Expr::Name(_) | Expr::Attribute(_) => {
                let definitions = self.records.definitions;
                let Some(name) = definitions.attribute_path(self.module, expr) else {
                    return;
                };
                if let Some(&id) = self.records.ids.get(&name) {
                    self.found.push(id);
                }
                let Some(located) = definitions.get(&name) else {
                    return;
                };
                match located.definition {
                    Definition::Value(value) => {
                        // Without a request for fields, a functional declaration is a record.
                        if self.nested.is_some() || !value.is_call_expr() {
                            self.follow(located.module, value);
                        }
                    }
                    Definition::Class(class)
                        if self.records.is_typed_dict(located.module, class, 0) =>
                    {
                        let Some(seen) = self.nested.as_deref_mut() else {
                            return;
                        };
                        if seen.insert(name) {
                            for base in class.bases() {
                                self.follow(located.module, base);
                            }
                            for field in class.body.iter().filter_map(Stmt::as_ann_assign_stmt) {
                                self.follow(located.module, &field.annotation);
                            }
                        }
                    }
                    _ => {}
                }
            }
            _ => visitor::walk_expr(self, expr),
        }
    }
}
