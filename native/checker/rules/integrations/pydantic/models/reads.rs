//! Evidence for replacing a mapping with an object. A mapping use anywhere
//! in production outweighs every field read, regardless of traversal order.
use super::Declaration;
use crate::checker::analysis::definitions::{Definition, Definitions};
use crate::checker::analysis::instances::{self, Value};
use crate::checker::rules::structure::StructureContext;
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{CmpOp, Comprehension, Expr, ExprContext, Keyword, Stmt};
use ruff_text_size::Ranged;
use std::collections::HashMap;

pub(super) struct Read<'a> {
    pub path: &'a str,
    pub line: usize,
    pub key: &'a str,
}

#[derive(Default)]
struct Evidence<'a> {
    read: Option<Read<'a>>,
    mapping: bool,
}

pub(super) fn collect<'a>(
    context: &StructureContext<'a>,
    candidates: &[Declaration<'a>],
) -> Vec<Option<Read<'a>>> {
    if candidates.is_empty() {
        return Vec::new();
    }
    let ids = candidates
        .iter()
        .enumerate()
        .map(|(index, item)| {
            let module = &context.sources[item.source].0.module;
            (format!("{module}.{}", item.name), index)
        })
        .collect();
    let mut evidence: Vec<_> = (0..candidates.len()).map(|_| Evidence::default()).collect();
    for (module, (source, parsed)) in context.sources.iter().enumerate() {
        let mut uses = Uses {
            definitions: context.definitions(),
            module,
            parsed,
            path: &source.path,
            ids: &ids,
            candidates,
            names: HashMap::new(),
            evidence: &mut evidence,
        };
        uses.visit_body(&parsed.module().body);
    }
    evidence
        .into_iter()
        .map(|item| item.read.filter(|_| !item.mapping))
        .collect()
}

type Record = Value<usize>;

struct Uses<'a, 'b> {
    definitions: &'b Definitions<'a>,
    module: usize,
    parsed: &'a ParsedSource,
    path: &'a str,
    ids: &'b HashMap<String, usize>,
    candidates: &'b [Declaration<'a>],
    names: HashMap<&'a str, Record>,
    evidence: &'b mut [Evidence<'a>],
}

impl<'a> Uses<'a, '_> {
    fn annotation(&self, module: usize, annotation: &Expr) -> Option<Record> {
        instances::annotated(self.definitions, module, annotation, |ty| {
            let name = self.definitions.attribute_path(module, ty)?;
            self.ids.get(&name).copied()
        })
    }

    fn value(&self, expr: &Expr) -> Option<Record> {
        match expr {
            Expr::Name(name) => self.names.get(name.id.as_str()).copied(),
            Expr::Subscript(item) => match self.value(&item.value)? {
                Record::Instance(id) if item.slice.is_string_literal_expr() => {
                    Some(Record::Field(id))
                }
                container => container.item(&item.slice),
            },
            Expr::Await(node) => self.value(&node.value),
            Expr::Call(call) => {
                if let Expr::Attribute(method) = call.func.as_ref()
                    && let Some(receiver) = self.value(&method.value)
                {
                    return receiver.mapping_method(method.attr.as_str());
                }
                let name = self.definitions.attribute_path(self.module, &call.func)?;
                if let Some(&id) = self.ids.get(&name) {
                    return Some(Record::Instance(id));
                }
                let located = self.definitions.get(&name)?;
                let Definition::Function(function) = located.definition else {
                    return None;
                };
                self.annotation(located.module, function.returns.as_deref()?)
            }
            _ => None,
        }
    }

    fn mapping(&mut self, expr: &Expr) {
        if let Some(Record::Instance(id)) = self.value(expr) {
            self.evidence[id].mapping = true;
        }
    }

    fn bind_item(&mut self, target: &'a Expr, source: &'a Expr) {
        self.mapping(source);
        self.visit_expr(source);
        let item = self.value(source).and_then(|v| v.iterated(target));
        self.visit_expr(target);
        if let Some((name, value)) = item {
            self.names.insert(name, value);
        }
    }

    fn comprehension(&mut self, generators: &'a [Comprehension], expressions: &[&'a Expr]) {
        let names = self.names.clone();
        for generator in generators {
            self.bind_item(&generator.target, &generator.iter);
            for condition in &generator.ifs {
                self.visit_expr(condition);
            }
        }
        for expression in expressions {
            self.visit_expr(expression);
        }
        self.names = names;
    }
}

impl<'a> Visitor<'a> for Uses<'a, '_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::ClassDef(class) => {
                if class.bases().iter().any(|base| {
                    self.definitions.is_one_of(
                        self.module,
                        base,
                        &["typing.Protocol", "typing_extensions.Protocol"],
                    )
                }) {
                    for stmt in &class.body {
                        if let Stmt::FunctionDef(method) = stmt
                            && let Some(result) = &method.returns
                            && let Some(value) = self.annotation(self.module, result)
                        {
                            self.evidence[value.record()].mapping = true;
                        }
                    }
                }
                let outer = std::mem::take(&mut self.names);
                self.visit_body(&class.body);
                self.names = outer;
            }
            Stmt::FunctionDef(function) => {
                let outer = std::mem::take(&mut self.names);
                for param in function.parameters.iter_non_variadic_params() {
                    let parameter = &param.parameter;
                    if let Some(annotation) = parameter.annotation()
                        && let Some(value) = self.annotation(self.module, annotation)
                    {
                        self.names.insert(parameter.name.as_str(), value);
                    }
                }
                self.visit_body(&function.body);
                self.names = outer;
            }
            Stmt::AnnAssign(node) if let Expr::Name(name) = node.target.as_ref() => {
                visitor::walk_stmt(self, stmt);
                if let Some(value) = self.annotation(self.module, &node.annotation) {
                    self.names.insert(name.id.as_str(), value);
                }
            }
            Stmt::Assign(node) => {
                let value = self.value(&node.value);
                visitor::walk_stmt(self, stmt);
                if let Some(value) = value {
                    for target in &node.targets {
                        if let Expr::Name(name) = target {
                            self.names.insert(name.id.as_str(), value);
                        }
                    }
                }
            }
            Stmt::For(node) => {
                self.bind_item(&node.target, &node.iter);
                self.visit_body(&node.body);
                self.visit_body(&node.orelse);
            }
            _ => visitor::walk_stmt(self, stmt),
        }
    }

    fn visit_keyword(&mut self, keyword: &'a Keyword) {
        if keyword.arg.is_none() {
            self.mapping(&keyword.value);
        }
        visitor::walk_keyword(self, keyword);
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        match expr {
            Expr::Name(name) if name.ctx != ExprContext::Load => {
                self.names.remove(name.id.as_str());
            }
            // Model validation can copy nested collections. Preserve writes
            // the caller expects to observe through the original mapping.
            Expr::Subscript(item)
                if item.ctx != ExprContext::Load
                    && let Some(Record::Field(id)) = self.value(&item.value) =>
            {
                self.evidence[id].mapping = true;
            }
            Expr::Call(call)
                if let Expr::Attribute(method) = call.func.as_ref()
                    && matches!(
                        method.attr.as_str(),
                        "update"
                            | "pop"
                            | "popitem"
                            | "setdefault"
                            | "clear"
                            | "append"
                            | "extend"
                            | "remove"
                            | "add"
                    )
                    && let Some(Record::Field(id)) = self.value(&method.value) =>
            {
                self.evidence[id].mapping = true;
            }
            Expr::Subscript(item) if let Some(Record::Instance(id)) = self.value(&item.value) => {
                if item.ctx == ExprContext::Load
                    && let Expr::StringLiteral(key) = item.slice.as_ref()
                    && self.candidates[id].fields.contains(key.value.to_str())
                {
                    self.evidence[id].read.get_or_insert_with(|| Read {
                        path: self.path,
                        line: self.parsed.text.line_at(usize::from(item.start())),
                        key: key.value.to_str(),
                    });
                } else {
                    self.evidence[id].mapping = true;
                }
            }
            Expr::Attribute(attr)
                if matches!(
                    attr.attr.as_str(),
                    "items"
                        | "keys"
                        | "values"
                        | "get"
                        | "update"
                        | "pop"
                        | "popitem"
                        | "setdefault"
                        | "clear"
                        | "copy"
                ) =>
            {
                self.mapping(&attr.value)
            }
            Expr::Dict(dict) => {
                for item in &dict.items {
                    if item.key.is_none() {
                        self.mapping(&item.value);
                    }
                }
            }
            Expr::Compare(compare) => {
                for (op, right) in compare.ops.iter().zip(compare.comparators()) {
                    if matches!(op, CmpOp::In | CmpOp::NotIn) {
                        self.mapping(right);
                    }
                }
            }
            Expr::ListComp(comp) => return self.comprehension(&comp.generators, &[&comp.elt]),
            Expr::SetComp(comp) => return self.comprehension(&comp.generators, &[&comp.elt]),
            Expr::Generator(comp) => return self.comprehension(&comp.generators, &[&comp.elt]),
            Expr::DictComp(comp) => {
                if let Some(key) = &comp.key {
                    return self.comprehension(&comp.generators, &[key, &comp.value]);
                }
                return self.comprehension(&comp.generators, &[&comp.value]);
            }
            Expr::Lambda(_) => return,
            _ => {}
        }
        visitor::walk_expr(self, expr);
    }
}
