//! One binding per kind, even when handlers register in other modules.
use crate::checker::analysis::bindings::{BindingCounts, Coverage};
use crate::checker::rules::integrations::fastapi::router_names::unique_binding;
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::violation::Violation;
use serde_json::json;

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let (role, constructor) = match input.rule.code.as_str() {
        "fastapi-canon/redundant-server-name" => {
            ("server", "fastapi_canon.integrations.mcp.McpServer")
        }
        "fastapi-canon/redundant-channel-name" => {
            ("channel", "fastapi_canon.websockets.WebSocketChannel")
        }
        _ => return Vec::new(),
    };
    let module = input.parsed.module();
    let counts = BindingCounts::new(module, Coverage::Direct);
    let Some(binding) = unique_binding(input, module, &counts, role, |name| name == constructor)
    else {
        return Vec::new();
    };
    let name = binding.name;
    let bare = name.trim_start_matches('_');
    if !bare
        .strip_suffix(role)
        .is_some_and(|prefix| prefix.ends_with('_'))
    {
        return Vec::new();
    }
    let suggested = binding.suggested;
    let (line, column) = input.place(binding.start);
    vec![input.violation(Finding{
        message:format!("the module's only {role} is named {name} instead of {suggested}"),
        line,column,end_line:None,end_column:None,
        expected:json!({"name":name,"suggested_name":suggested,"automatic_rename":false}),
        hint:format!("Rename {name} to {suggested} and update imports and decorators. Preserve registrations and public exports."),
        fix:None,
    })]
}
