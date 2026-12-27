//! modeling/anonymous-dict-return reviews return literals whose string keys spell out a record.
use super::structure::{StructureContext, StructureFinding};
use super::tuples;
use crate::checker::analysis::bindings::{qualified_name, root_name, unshadowed_bindings};
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::dictionaries::{assignment, plain_mapping, string_keys};
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprDict, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashMap;

pub const DEFAULT_MIN_KEYS: usize = 3;
const HINT: &str = "Use a dataclass for an internal record or a Pydantic model for validation. \
    For dictionary output from a validated model, use model_dump(include=...) and check the serialized fields.";
pub(super) const WIRE_METHODS: [&str; 6] = [
    "as_dict",
    "asdict",
    "dict",
    "model_dump",
    "to_dict",
    "to_json",
];

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (file, parsed))| {
            let minimum = context.contracts.threshold(
                &file.module,
                "anonymous_dict_min_keys",
                DEFAULT_MIN_KEYS,
            );
            let tree = parsed.module();
            let bindings = unshadowed_bindings(&parsed.text.text, tree, &["dict", "str"]);
            let mut returns = Returns {
                module,
                definitions,
                bindings: &bindings,
                eligible: false,
                found: Vec::new(),
            };
            returns.visit_body(&tree.body);
            returns.found.into_iter().filter_map(move |dict| {
                let keys = string_keys(dict)?;
                if keys.len() < minimum {
                    return None;
                }
                let (line, column) = parsed.text.position(usize::from(dict.start()));
                Some(StructureFinding {
                    message: format!("returned dictionary has {} fixed string keys", keys.len()),
                    path: file.path.clone(),
                    position: Some((line, column + 1)),
                    source_module: Some(file.module.clone()),
                    expected: json!({"keys": keys, "count": keys.len(), "min_keys": minimum}),
                    hint: HINT.to_owned(),
                    ..StructureFinding::default()
                })
            })
        })
        .collect()
}

struct Returns<'a, 'b> {
    module: usize,
    definitions: &'b Definitions<'a>,
    bindings: &'b HashMap<String, String>,
    eligible: bool,
    found: Vec<&'a ExprDict>,
}

impl Returns<'_, '_> {
    fn mapping(&self, annotation: &Expr) -> bool {
        plain_mapping(annotation, self.bindings)
            || self
                .definitions
                .outer_mapping(self.module, annotation)
                .is_some_and(|mapping| mapping.alias)
    }

    fn eligible(&self, function: &StmtFunctionDef) -> bool {
        if tuples::dictated(function) || WIRE_METHODS.contains(&function.name.as_str()) {
            return false;
        }
        if function.decorator_list.iter().any(|decorator| {
            qualified_name(&decorator.expression, self.bindings).is_some_and(|name| {
                matches!(
                    name.as_str(),
                    "typing.override"
                        | "typing_extensions.override"
                        | "typing.overload"
                        | "typing_extensions.overload"
                )
            })
        }) {
            return false;
        }
        function
            .returns
            .as_deref()
            .is_none_or(|annotation| self.mapping(annotation))
    }
}

impl<'a> Visitor<'a> for Returns<'a, '_> {
    fn visit_body(&mut self, body: &'a [Stmt]) {
        for (index, statement) in body.iter().enumerate() {
            if self.eligible
                && let Stmt::Return(node) = statement
            {
                match node.value.as_deref() {
                    Some(Expr::Dict(dict)) => self.found.push(dict),
                    Some(Expr::Name(name)) => {
                        let name = name.id.as_str();
                        // Stay in one suite. A direct call such as save_user(user)
                        // may consume the record before the function returns it.
                        let previous = body[..index]
                            .iter()
                            .rev()
                            .find(|stmt| !simple_call(stmt, name));
                        if let Some((bound, dict)) =
                            previous.and_then(|stmt| assignment(stmt, |ty| self.mapping(ty)))
                            && bound == name
                        {
                            self.found.push(dict);
                        }
                    }
                    _ => {}
                }
            } else {
                self.visit_stmt(statement);
            }
        }
    }

    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(function) => {
                let previous = self.eligible;
                self.eligible = self.eligible(function);
                self.visit_body(&function.body);
                self.eligible = previous;
            }
            _ => visitor::walk_stmt(self, statement),
        }
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}

fn simple_call(statement: &Stmt, name: &str) -> bool {
    let Stmt::Expr(node) = statement else {
        return false;
    };
    let value = match node.value.as_ref() {
        Expr::Await(node) => node.value.as_ref(),
        value => value,
    };
    let Expr::Call(call) = value else {
        return false;
    };
    root_name(&call.func).is_some_and(|root| root != name)
        && call
            .arguments
            .args
            .iter()
            .all(|arg| matches!(arg, Expr::Name(_)))
        && call
            .arguments
            .keywords
            .iter()
            .all(|kw| matches!(kw.value, Expr::Name(_)))
}
