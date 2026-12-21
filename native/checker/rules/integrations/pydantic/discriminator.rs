//! A project-selected Python field name, independent of serialized aliases.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, direct_import_bindings, qualified_name, typing_name,
};
use crate::checker::analysis::nodes::subscript_parts;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Operator, Stmt};
use ruff_text_size::Ranged;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let Some(preferred) = input
        .contracts
        .policy_for(&input.source.module, "discriminator_name")
        .and_then(|contract| contract.value.as_str())
    else {
        return Vec::new();
    };
    let module = input.parsed.module();
    let counts = BindingCounts::new(module, Coverage::Full);
    if counts.get("*") > 0 {
        return Vec::new();
    }
    let mut imports = direct_import_bindings(module, &input.source.module, input.source.is_package);
    imports.retain(|name, _| counts.get(name) == 1);
    let mut fields = Fields {
        imports,
        keys: Vec::new(),
    };
    fields.visit_body(&module.body);
    fields
        .keys
        .into_iter()
        .filter_map(|key| {
            let actual = key.value.to_str();
            if actual == preferred {
                return None;
            }
            let (line, column) = input.place(key.start());
            let hint = format!(
                "Rename the tag field on each variant to {preferred} and update the discriminator. \
             Check aliases and external schemas first."
            );
            Some(input.violation(Finding {
                message: format!(
                    "Pydantic union uses discriminator {actual:?} instead of {preferred:?}"
                ),
                line,
                column,
                end_line: None,
                end_column: None,
                expected: json!({"actual":actual,"discriminator_name":preferred}),
                hint,
                fix: None,
            }))
        })
        .collect()
}

struct Fields<'a> {
    imports: Names<'a>,
    keys: Vec<&'a ruff_python_ast::ExprStringLiteral>,
}

impl<'a> Fields<'a> {
    fn union(&self, expr: &Expr) -> bool {
        match expr {
            Expr::BinOp(op) => op.op == Operator::BitOr,
            Expr::Subscript(item) => {
                typing_name(&item.value, &self.imports) == Some("Union")
                    && subscript_parts(&item.slice).len() > 1
            }
            _ => false,
        }
    }

    fn field(&mut self, expr: &'a Expr) {
        let Expr::Call(call) = expr else { return };
        if !matches!(
            qualified_name(&call.func, &self.imports).as_deref(),
            Some("pydantic.Field" | "pydantic.fields.Field")
        ) {
            return;
        }
        for kw in &call.arguments.keywords {
            if kw
                .arg
                .as_ref()
                .is_some_and(|arg| arg.as_str() == "discriminator")
                && let Expr::StringLiteral(key) = &kw.value
            {
                self.keys.push(key);
            }
        }
    }
}

impl<'a> Visitor<'a> for Fields<'a> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        if let Stmt::AnnAssign(node) = stmt
            && self.union(&node.annotation)
            && let Some(value) = node.value.as_deref()
        {
            self.field(value)
        }
        visitor::walk_stmt(self, stmt);
    }
    fn visit_expr(&mut self, expr: &'a Expr) {
        if let Expr::Subscript(item) = expr
            && typing_name(&item.value, &self.imports) == Some("Annotated")
            && let [base, metadata @ ..] = subscript_parts(&item.slice)
            && self.union(base)
        {
            for value in metadata {
                self.field(value)
            }
        }
        visitor::walk_expr(self, expr);
    }
}
