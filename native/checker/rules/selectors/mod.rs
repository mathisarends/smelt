//! Generic queries selected by a rule pack. The manifest owns import paths and policy.
mod declarations;
mod decorators;
mod factories;
pub(in crate::checker) mod instances;
mod responses;

use super::RuleInput;
use super::structure::{StructureContext, StructureFinding};
use crate::checker::project_rules::pack::Selector;
use crate::checker::violation::Violation;

pub(in crate::checker) fn check(input: &RuleInput<'_>, selector: &Selector) -> Vec<Violation> {
    match selector {
        Selector::InstanceName {
            constructors,
            name,
            decorates,
            prefix_only,
        } => instances::check(input, constructors, name, *decorates, *prefix_only),
        Selector::DecoratorKeywords {
            constructors,
            methods,
            enabled_by,
            required,
        } => decorators::check(input, constructors, methods, enabled_by, required),
        Selector::RedundantResponse(rule) => responses::check(input, rule),
        Selector::ForwardingFactory(_) | Selector::SeparateDeclarations(_) => {
            unreachable!("structure query")
        }
    }
}

pub(super) fn structure(context: &StructureContext<'_>, code: &str) -> Vec<StructureFinding> {
    let query = context
        .plans
        .iter()
        .find(|p| p.code == code)
        .and_then(|p| p.structure_selector());
    match query {
        Some(Selector::ForwardingFactory(rule)) => factories::check(context, rule),
        Some(Selector::SeparateDeclarations(rule)) => {
            let mut found = declarations::check_models(context, rule);
            found.extend(declarations::check_errors(context, rule));
            found
        }
        _ => unreachable!("file query"),
    }
}
