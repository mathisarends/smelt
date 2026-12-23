//! idioms/forbidden-broad-suppress: `contextlib.suppress` with an exception that hides bugs.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashMap;

const BROAD: [&str; 2] = ["BaseException", "Exception"];
const HINT: &str = "Remove suppress if the block cannot raise. Otherwise name the expected exceptions. If cleanup must continue after any error, catch Exception and log the traceback.";
const CANCELLATION_HINT: &str = "Name the expected exceptions and preserve caller cancellation. When stopping a task, inspect the result of await asyncio.gather(task, return_exceptions=True) after task.cancel().";

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let mut calls = SuppressCalls {
        names: unshadowed_bindings(&input.parsed.text.text, module, &BROAD),
        found: Vec::new(),
    };
    calls.visit_body(&module.body);
    calls
        .found
        .iter()
        .map(|&(call, exception)| {
            let (line, column) = input.place(call.start());
            input.violation(Finding {
                message: format!("suppress({exception}) also hides programming errors"),
                line,
                column,
                end_line: None,
                end_column: None,
                expected: json!({"exception": exception}),
                hint: calls.hint(call).to_owned(),
                fix: None,
            })
        })
        .collect()
}

struct SuppressCalls<'a> {
    names: HashMap<String, String>,
    found: Vec<(&'a ExprCall, &'static str)>,
}

impl SuppressCalls<'_> {
    fn hint(&self, call: &ExprCall) -> &'static str {
        if call.arguments.args.iter().any(|argument| {
            matches!(
                qualified_name(argument, &self.names).as_deref(),
                Some(
                    "builtins.BaseException"
                        | "asyncio.CancelledError"
                        | "asyncio.exceptions.CancelledError"
                )
            )
        }) {
            CANCELLATION_HINT
        } else {
            HINT
        }
    }

    fn broad_exception(&self, call: &ExprCall) -> Option<&'static str> {
        if qualified_name(&call.func, &self.names)? != "contextlib.suppress" {
            return None;
        }
        call.arguments.args.iter().find_map(|argument| {
            let name = qualified_name(argument, &self.names)?;
            let builtin = name.strip_prefix("builtins.")?;
            BROAD.into_iter().find(|broad| *broad == builtin)
        })
    }
}

impl<'a> Visitor<'a> for SuppressCalls<'a> {
    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression
            && let Some(exception) = self.broad_exception(call)
        {
            self.found.push((call, exception));
        }
        visitor::walk_expr(self, expression);
    }
}
