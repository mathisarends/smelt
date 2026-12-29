//! typing/implicit-keyword-contract: definitions that accept any keyword and calls that hide
//! which of the declared keywords they pass.
mod callees;
mod options;

pub(in crate::checker::rules) use callees::keyed_types;

use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{annotation_name, qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::{is_constant, walk_statements};
use crate::checker::analysis::walk::{TreeNode, nodes_below};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    CmpOp, Comprehension, Expr, ExprContext, Keyword, Parameters, Pattern, Stmt,
};
use ruff_text_size::{Ranged, TextSize};
use serde_json::{Value, json};
use std::collections::HashSet;

/// A finding of one file before its offset becomes a line.
struct Reported {
    start: TextSize,
    message: String,
    expected: Value,
    hint: String,
}

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let per_file: Vec<Vec<StructureFinding>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (file, parsed))| {
            let mut reported = open_parameters(parsed);
            let single_use = options::single_use(parsed);
            // The single-use dictionary names its keys, so its finding says more.
            let known: HashSet<TextSize> = single_use.iter().map(|item| item.start).collect();
            reported.extend(single_use);
            reported.extend(
                callees::hidden_keywords(definitions, module, parsed, context.plans)
                    .into_iter()
                    .filter(|item| !known.contains(&item.start)),
            );
            reported
                .into_iter()
                .map(|item| finding(file, parsed, item))
                .collect()
        })
        .collect();
    per_file.into_iter().flatten().collect()
}

fn finding(file: &SourceFile, parsed: &ParsedSource, reported: Reported) -> StructureFinding {
    let (line, column) = parsed.text.position(usize::from(reported.start));
    StructureFinding {
        message: reported.message,
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: reported.expected,
        hint: reported.hint,
        ..StructureFinding::default()
    }
}

/// Functions whose ** parameter accepts anything and whose body reads it.
fn open_parameters(parsed: &ParsedSource) -> Vec<Reported> {
    let module = parsed.module();
    let bindings = unshadowed_bindings(
        &parsed.text.text,
        module,
        &["object", "classmethod", "staticmethod"],
    );
    let mut found = Vec::new();
    for statement in walk_statements(module) {
        let Stmt::FunctionDef(function) = statement else {
            continue;
        };
        let Some(parameter) = &function.parameters.kwarg else {
            continue;
        };
        let name = function.name.as_str();
        if (name.starts_with("__") && name.ends_with("__"))
            || function.decorator_list.iter().any(|decorator| {
                !matches!(
                    qualified_name(&decorator.expression, &bindings).as_deref(),
                    Some("builtins.classmethod" | "builtins.staticmethod")
                )
            })
            || function.body.iter().all(|stmt| match stmt {
                Stmt::Pass(_) | Stmt::Raise(_) => true,
                Stmt::Expr(node) => is_constant(&node.value),
                _ => false,
            })
        {
            continue;
        }
        let kind = match parameter.annotation.as_deref() {
            None => "unannotated",
            Some(annotation) => match annotation_name(annotation, &bindings).as_deref() {
                Some("typing.Any" | "typing_extensions.Any") => "Any",
                Some("builtins.object") => "object",
                _ => continue,
            },
        };
        let param = parameter.name.as_str();
        let mut usage = Usage {
            names: HashSet::from([param]),
            depth: 0,
            fixed: false,
            forwarded: false,
            other: false,
        };
        usage.visit_body(&function.body);
        // A whole mapping is the data. A pure forwarding call is checked
        // at the callee, so it does not need a second signature finding.
        if !usage.fixed && !(usage.forwarded && usage.other) {
            continue;
        }
        found.push(Reported {
            start: parameter.name.start(),
            message: format!("{name} accepts arbitrary keys and values through **{param}"),
            expected: json!({"function": name, "parameter": param, "kind": kind}),
            hint: "Declare keyword-only parameters or accept a named options model. Use Unpack[Options] for a fixed keyword interface.".to_owned(),
        });
    }
    found
}

struct Usage<'a> {
    /// The parameter and the plain aliases of it.
    names: HashSet<&'a str>,
    /// How many statements of the function enclose the current one.
    depth: usize,
    fixed: bool,
    forwarded: bool,
    other: bool,
}

impl<'a> Usage<'a> {
    fn parameter(&self, expr: &Expr) -> bool {
        matches!(expr, Expr::Name(name) if self.names.contains(name.id.as_str()))
    }

    fn keys(&self, expr: &Expr) -> bool {
        if self.parameter(expr) {
            return true;
        }
        let Expr::Call(call) = expr else {
            return false;
        };
        match call.func.as_ref() {
            Expr::Attribute(attr) => attr.attr.as_str() == "keys" && self.parameter(&attr.value),
            Expr::Name(name) => {
                name.id.as_str() == "set" && call.arguments.args.iter().any(|arg| self.keys(arg))
            }
            _ => false,
        }
    }

    /// Whether one side is a set of literal names and the other holds the keys.
    fn compares_names(&self, left: &Expr, right: &Expr) -> bool {
        (literal_names(left) && self.keys(right)) || (self.keys(left) && literal_names(right))
    }

    fn literal_item(&self, expr: &Expr) -> bool {
        matches!(expr, Expr::Subscript(item)
            if self.parameter(&item.value) && item.slice.is_string_literal_expr())
    }

    fn enter_scope(&mut self, parameters: &'a Parameters) -> HashSet<&'a str> {
        // Defaults are evaluated before the parameters shadow the outer names.
        self.visit_parameters(parameters);
        let outer = self.names.clone();
        for parameter in parameters {
            self.names.remove(parameter.name().as_str());
        }
        outer
    }

    fn comprehension(&mut self, generators: &'a [Comprehension], elements: &[&'a Expr]) {
        let outer = self.names.clone();
        for generator in generators {
            self.visit_expr(&generator.iter);
            for node in nodes_below(TreeNode::Expression(&generator.target)) {
                if let TreeNode::Expression(Expr::Name(name)) = node
                    && name.ctx == ExprContext::Store
                {
                    self.names.remove(name.id.as_str());
                }
            }
            for condition in &generator.ifs {
                self.visit_expr(condition);
            }
        }
        for element in elements {
            self.visit_expr(element);
        }
        self.names = outer;
    }

    /// Follow a plain alias. A conditional assignment may leave the parameter in place.
    fn bind(&mut self, target: &'a Expr, alias: bool) {
        let Expr::Name(name) = target else {
            return;
        };
        if alias {
            self.names.insert(name.id.as_str());
        } else if self.depth == 0 {
            self.names.remove(name.id.as_str());
        }
    }
}

impl<'a> Visitor<'a> for Usage<'a> {
    // A dictionary display copies data. Only a ** call argument forwards it.
    fn visit_keyword(&mut self, keyword: &'a Keyword) {
        if keyword.arg.is_none() && self.parameter(&keyword.value) {
            self.forwarded = true;
        } else {
            visitor::walk_keyword(self, keyword);
        }
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        match expr {
            Expr::Name(_) if self.parameter(expr) => self.other = true,
            // Adding a key says nothing about the keys that callers pass.
            Expr::Subscript(item) if item.ctx != ExprContext::Store && self.literal_item(expr) => {
                self.fixed = true;
            }
            Expr::Call(call)
                if let Expr::Attribute(attr) = call.func.as_ref()
                    && self.parameter(&attr.value)
                    && matches!(
                        attr.attr.as_str(),
                        "get" | "pop" | "setdefault" | "__getitem__"
                    )
                    && call
                        .arguments
                        .args
                        .first()
                        .is_some_and(Expr::is_string_literal_expr) =>
            {
                self.fixed = true;
            }
            Expr::Compare(compare) => {
                for (op, pair) in compare.ops.iter().zip(compare.operands.windows(2)) {
                    let [left, right] = pair else { continue };
                    let member = matches!(op, CmpOp::In | CmpOp::NotIn)
                        && left.is_string_literal_expr()
                        && self.keys(right);
                    self.fixed |= member || self.compares_names(left, right);
                }
            }
            Expr::BinOp(node) => self.fixed |= self.compares_names(&node.left, &node.right),
            Expr::Lambda(node) if let Some(parameters) = &node.parameters => {
                let outer = self.enter_scope(parameters);
                self.visit_expr(&node.body);
                self.names = outer;
                return;
            }
            Expr::ListComp(node) => return self.comprehension(&node.generators, &[&node.elt]),
            Expr::SetComp(node) => return self.comprehension(&node.generators, &[&node.elt]),
            Expr::Generator(node) => return self.comprehension(&node.generators, &[&node.elt]),
            Expr::DictComp(node) => {
                let mut elements: Vec<&Expr> = node.key.as_deref().into_iter().collect();
                elements.push(&node.value);
                return self.comprehension(&node.generators, &elements);
            }
            _ => {}
        }
        visitor::walk_expr(self, expr);
    }

    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::ClassDef(_) => return,
            Stmt::FunctionDef(function) => {
                // A closure reads the same mapping unless it binds the name itself.
                let outer = self.enter_scope(&function.parameters);
                let depth = std::mem::take(&mut self.depth);
                self.visit_body(&function.body);
                self.depth = depth;
                self.names = outer;
                return;
            }
            Stmt::AugAssign(node) => self.fixed |= self.literal_item(&node.target),
            Stmt::Match(node) if self.parameter(&node.subject) => {
                self.fixed |= node.cases.iter().any(|case| names_key(&case.pattern));
            }
            _ => {}
        }
        self.depth += 1;
        visitor::walk_stmt(self, stmt);
        self.depth -= 1;
        match stmt {
            Stmt::Assign(node) => {
                let alias = self.parameter(&node.value);
                for target in &node.targets {
                    self.bind(target, alias);
                }
            }
            Stmt::AnnAssign(node) => {
                if let Some(value) = &node.value {
                    self.bind(&node.target, self.parameter(value));
                }
            }
            _ => {}
        }
    }
}

fn literal_names(expr: &Expr) -> bool {
    matches!(expr, Expr::Set(set) if set.elts.iter().all(Expr::is_string_literal_expr))
}

/// Whether a pattern reads a mapping by a literal key.
fn names_key(pattern: &Pattern) -> bool {
    match pattern {
        Pattern::MatchMapping(node) => node.keys.iter().any(Expr::is_string_literal_expr),
        Pattern::MatchAs(node) => node.pattern.as_deref().is_some_and(names_key),
        Pattern::MatchOr(node) => node.patterns.iter().any(names_key),
        _ => false,
    }
}
