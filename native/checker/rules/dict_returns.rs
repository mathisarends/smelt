//! TYP009 reviews return literals whose string keys spell out a record.
use super::{Finding, RuleInput, tuples};
use crate::checker::analysis::bindings::{annotation_name, qualified_name, unshadowed_bindings};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprDict, Stmt, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{BTreeSet, HashMap};

const DEFAULT_MIN_KEYS: usize = 3;
const WIRE_METHODS: [&str; 5] = ["as_dict", "asdict", "dict", "model_dump", "to_dict"];

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let minimum = input.contracts.threshold(
        &input.source.module,
        "anonymous_dict_min_keys",
        DEFAULT_MIN_KEYS,
    );
    let tree = input.parsed.module();
    let bindings = unshadowed_bindings(&input.parsed.text.text, tree, &["dict", "str"]);
    let mut returns = Returns {
        bindings: &bindings,
        eligible: false,
        found: Vec::new(),
    };
    returns.visit_body(&tree.body);
    returns.found.into_iter().filter_map(|dict| {
        let keys: BTreeSet<_> = dict.items.iter().map(|item| match item.key.as_ref()? {
            Expr::StringLiteral(key) => Some(key.value.to_str()),
            _ => None,
        }).collect::<Option<_>>()?;
        if keys.len() < minimum {
            return None;
        }
        let (line, column) = input.place(dict.start());
        Some(input.violation(Finding {
            message: format!("returned dictionary has {} fixed string keys", keys.len()),
            line, column, end_line: None, end_column: None,
            expected: json!({"keys": keys, "count": keys.len(), "min_keys": minimum}),
            hint: "Name the fields with a dataclass or TypedDict when the value represents a record.".to_owned(),
            fix: None,
        }))
    }).collect()
}

struct Returns<'a, 'b> {
    bindings: &'b HashMap<String, String>,
    eligible: bool,
    found: Vec<&'a ExprDict>,
}

impl Returns<'_, '_> {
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
        let Some(annotation) = function.returns.as_deref() else {
            return true;
        };
        if !matches!(
            annotation_name(annotation, self.bindings).as_deref(),
            Some("builtins.dict" | "typing.Dict" | "typing.Mapping" | "collections.abc.Mapping")
        ) || matches!(annotation, Expr::StringLiteral(_))
        {
            return false;
        }
        let Expr::Subscript(subscript) = annotation else {
            return true;
        };
        let Expr::Tuple(arguments) = subscript.slice.as_ref() else {
            return false;
        };
        matches!(arguments.elts.as_slice(), [key_type, _] if qualified_name(key_type, self.bindings).as_deref() == Some("builtins.str"))
    }
}

impl<'a> Visitor<'a> for Returns<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(function) => {
                let previous = self.eligible;
                self.eligible = self.eligible(function);
                self.visit_body(&function.body);
                self.eligible = previous;
            }
            Stmt::Return(node) if self.eligible => {
                if let Some(Expr::Dict(dict)) = node.value.as_deref() {
                    self.found.push(dict);
                }
            }
            _ => visitor::walk_stmt(self, statement),
        }
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}
