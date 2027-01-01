//! `dishka/redundant-provider`: provider methods that only forward to a constructor.
use crate::checker::project_rules::pack::Factory;
use crate::checker::rules::selectors::factories;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use std::sync::LazyLock;

static PROVIDER_METHOD: LazyLock<Factory> = LazyLock::new(|| Factory {
    base: "dishka.Provider".to_owned(),
    decorator: "dishka.provide".to_owned(),
    options: ["scope", "cache", "provides", "override"]
        .map(str::to_owned)
        .to_vec(),
    result_keyword: "provides".to_owned(),
});

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    factories::check(context, &PROVIDER_METHOD)
}
