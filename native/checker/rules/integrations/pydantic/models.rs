//! pydantic/prefer-model: review explicit TypedDict contracts in packages that prefer validation.
use crate::checker::analysis::bindings::{qualified_name, unshadowed_bindings};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::{Expr, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let module = input.parsed.module();
    let bindings = unshadowed_bindings(&input.parsed.text.text, module, &[]);
    let typed_dict = |expr: &Expr| {
        matches!(
            qualified_name(expr, &bindings).as_deref(),
            Some("typing.TypedDict" | "typing_extensions.TypedDict")
        )
    };
    let mut found = Vec::new();
    for statement in &module.body {
        let (name, start, kind) = match statement {
            Stmt::ClassDef(class) if class.bases().iter().any(typed_dict) => {
                (class.name.as_str(), class.name.start(), "class")
            }
            Stmt::Assign(node) => {
                let [Expr::Name(target)] = node.targets.as_slice() else {
                    continue;
                };
                let Expr::Call(call) = node.value.as_ref() else {
                    continue;
                };
                if !typed_dict(&call.func) {
                    continue;
                }
                (target.id.as_str(), target.start(), "functional")
            }
            _ => continue,
        };
        let (line, column) = input.place(start);
        found.push(input.violation(Finding {
            message: format!("{name} declares a TypedDict in a package that prefers Pydantic models"),
            line, column, end_line: None, end_column: None,
            expected: json!({"name": name, "kind": kind}),
            hint: "Use the project's Pydantic model base when input needs validation. Preserve mapping contracts required by callers.".to_owned(),
            fix: None,
        }));
    }
    found
}
