//! typing/untyped-dict-return: functions whose declared result is a dictionary of `Any`.
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{BindingCounts, FileBindings, qualified_name, root_name};
use crate::checker::analysis::nodes::walk_statements;
use crate::checker::analysis::unparse::unparse;
use crate::checker::rules::dict_returns::WIRE_METHODS;
use crate::checker::rules::tuples::dictated;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;
use std::cell::OnceCell;
use std::collections::HashMap;

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let per_file: Vec<Vec<StructureFinding>> = context
        .sources
        .par_iter()
        .enumerate()
        .map(|(module, (file, parsed))| {
            let mut found = Vec::new();
            let bindings = FileBindings::new(parsed);
            let module_imports = OnceCell::new();
            for statement in walk_statements(parsed.module()) {
                let Stmt::FunctionDef(function) = statement else {
                    continue;
                };
                let Some(returns) = function.returns.as_deref() else {
                    continue;
                };
                let name = function.name.as_str();
                if dictated(function) || WIRE_METHODS.contains(&name) {
                    continue;
                }
                let Some(mapping) = definitions.untyped_mapping(module, returns) else {
                    continue;
                };
                if definitions.outer_mapping(module, returns).is_some() {
                    let top_level = parsed
                        .module()
                        .body
                        .iter()
                        .any(|item| std::ptr::eq(item, statement));
                    let imports = if top_level {
                        module_imports.get_or_init(|| bindings.module_imports())
                    } else {
                        // Enclosing scopes can also shadow a name.
                        bindings.imports()
                    };
                    if forwards_open_mapping(statement, &function.body, imports) {
                        continue;
                    }
                }
                let annotation = unparse(&parsed.text.text, returns);
                let reason = mapping.reason();
                let (line, column) = parsed.text.position(usize::from(returns.start()));
                found.push(StructureFinding {
                    message: format!("{name} returns {annotation}, {reason}"),
                    path: file.path.clone(),
                    position: Some((line, column + 1)),
                    source_module: Some(file.module.clone()),
                    expected: json!({
                        "function": name,
                        "returns": annotation,
                        "alias": mapping.alias,
                        "automatic_rewrite": false,
                    }),
                    hint: mapping.hint(),
                    ..StructureFinding::default()
                });
            }
            found
        })
        .collect();
    per_file.into_iter().flatten().collect()
}

/// Require at least one return, and direct calls on every explicit return path.
fn forwards_open_mapping(
    statement: &Stmt,
    body: &[Stmt],
    imports: &HashMap<String, String>,
) -> bool {
    let mut returns = LibraryReturns {
        imports,
        locals: BindingCounts::of_statements([statement]),
        seen: false,
        other: false,
    };
    returns.visit_body(body);
    returns.seen && !returns.other
}

struct LibraryReturns<'a, 'b> {
    imports: &'a HashMap<String, String>,
    locals: BindingCounts<'b>,
    seen: bool,
    other: bool,
}

impl<'a> Visitor<'a> for LibraryReturns<'_, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
            Stmt::Return(node) => {
                self.seen = true;
                let callee = node
                    .value
                    .as_deref()
                    .and_then(Expr::as_call_expr)
                    .filter(|call| {
                        root_name(&call.func).is_some_and(|name| self.locals.get(name) == 0)
                    })
                    .and_then(|call| qualified_name(&call.func, self.imports));
                self.other |= !matches!(
                    callee.as_deref(),
                    Some("typing.get_type_hints" | "tomllib.load" | "tomllib.loads")
                );
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Lambda(_) => return,
            Expr::Yield(_) | Expr::YieldFrom(_) => self.other = true,
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }
}
