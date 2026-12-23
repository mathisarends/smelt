//! modeling/mutable-field-in-frozen-dataclass: `modeling/mutable-field-in-frozen-dataclass`.
use super::{Finding, RuleInput};
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::analysis::nodes::{all_classes, parse_eval, subscript_parts};
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Operator, Stmt, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashMap;

/// The mutable collection behind a name that is no built-in type.
pub(super) type AliasLookup<'a> = &'a dyn Fn(&Expr) -> Option<(String, &'static str)>;

/// Return the first mutable alternative of the field itself. A container's
/// element types do not describe the field and must stay opaque.
pub(super) fn mutable_collection(
    annotation: &Expr,
    bindings: &HashMap<String, String>,
    unwrap_annotated: bool,
    alias: AliasLookup<'_>,
) -> Option<(String, &'static str)> {
    let member = |expr: &Expr| mutable_collection(expr, bindings, unwrap_annotated, alias);
    let kind = match annotation {
        Expr::StringLiteral(text) => {
            return member(parse_eval(text.value.to_str())?.expr());
        }
        Expr::BinOp(op) if op.op == Operator::BitOr => {
            return member(&op.left).or_else(|| member(&op.right));
        }
        Expr::Subscript(item) => {
            let outer = qualified_name(&item.value, bindings)?;
            match outer.as_str() {
                "typing.Optional" | "typing_extensions.Optional" => {
                    return member(&item.slice);
                }
                "typing.Union" | "typing_extensions.Union" => {
                    return subscript_parts(&item.slice).iter().find_map(member);
                }
                "typing.Annotated" | "typing_extensions.Annotated" if unwrap_annotated => {
                    let [base, _, ..] = subscript_parts(&item.slice) else {
                        return None;
                    };
                    return member(base);
                }
                _ => outer,
            }
        }
        _ => match qualified_name(annotation, bindings) {
            Some(name) if name.starts_with("builtins.") => name,
            _ => return alias(annotation),
        },
    };
    let alternative = match kind.as_str() {
        "builtins.dict" => "a defensive copy behind MappingProxyType, exposed as Mapping",
        "builtins.list" => "tuple",
        "builtins.set" => "frozenset",
        _ => return None,
    };
    Some((kind, alternative))
}

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let classes = all_classes(module);
    if classes.iter().all(|owner| owner.decorator_list.is_empty()) {
        return Vec::new();
    }
    let bindings = unshadowed_bindings(&input.parsed.text.text, module, &["dict", "list", "set"]);
    let mut found = Vec::new();
    for owner in classes {
        if !is_frozen(owner, &bindings) {
            continue;
        }
        for field in &owner.body {
            let Stmt::AnnAssign(field) = field else {
                continue;
            };
            let Expr::Name(target) = field.target.as_ref() else {
                continue;
            };
            let Some((kind, replacement)) =
                mutable_collection(&field.annotation, &bindings, false, &|_| None)
            else {
                continue;
            };
            let (line, column) = input.place(field.start());
            found.push(input.violation(Finding {
                message: format!(
                    "Frozen dataclass {}.{} contains mutable {} contents",
                    owner.name,
                    target.id,
                    kind.strip_prefix("builtins.").unwrap_or(&kind)
                ),
                line,
                column,
                end_line: None,
                end_column: None,
                expected: json!({
                    "class": owner.name.as_str(),
                    "field": target.id.as_str(),
                    "mutable_type": kind,
                    "automatic_rewrite": false,
                }),
                hint: format!("Review ownership; consider {replacement}."),
                fix: None,
            }));
        }
    }
    found
}

fn is_frozen(owner: &StmtClassDef, bindings: &HashMap<String, String>) -> bool {
    owner.decorator_list.iter().any(|decorator| {
        let Expr::Call(call) = &decorator.expression else {
            return false;
        };
        let keywords = &call.arguments.keywords;
        qualified_name(&call.func, bindings).as_deref() == Some("dataclasses.dataclass")
            && keywords.iter().all(|keyword| keyword.arg.is_some())
            && keywords.iter().any(|keyword| {
                keyword.arg.as_ref().is_some_and(|name| name == "frozen")
                    && matches!(&keyword.value, Expr::BooleanLiteral(value) if value.value)
            })
    })
}
