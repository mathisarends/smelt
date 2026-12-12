//! Ported rules. Each keeps the code, messages and payload of its Python original.
mod aliases;
mod annotation_quotes;
mod assignments;
mod broad_excepts;
mod call_arguments;
mod call_order;
mod call_receivers;
mod callables;
mod comprehensions;
mod conditional_expressions;
mod constants;
mod constructors;
mod context_managers;
mod dataclass_options;
pub mod definition_order;
mod delegates;
pub mod dependencies;
mod dict_returns;
mod discriminators;
mod domain_exceptions;
mod durations;
mod enum_styles;
mod exports;
pub(super) mod project;
pub(crate) use exports::explicit_exports;
mod frozen_collections;
mod generic_syntax;
mod headers;
mod interface_docstrings;
mod kwargs;
mod loop_collections;
mod narrowing_asserts;
mod none_defaults;
mod parallel_fields;
mod parameters;
mod private_definitions;
mod project_bases;
mod providers;
mod pydantic_models;
mod redundant_comments;
mod reexport_convention;
mod secret_settings;
mod stateful_dataclasses;
pub mod structure;
pub mod testing;
mod tool_suppressions;
mod tuples;
mod type_dispatch;
mod unpacking;

use super::analysis::python_target::PythonTargets;
use super::contracts::Contracts;
use super::files::SourceFile;
use super::settings::CatalogRule;
use super::source::ParsedSource;
use super::violation::Violation;
use ruff_text_size::TextSize;
use serde_json::Value;

pub const PORTED: [&str; 121] = [
    "ARC001", "ARC002", "ARC003", "ARC004", "ARC005", "ARC006", "ARC007", "ARC008", "ARC009",
    "ARC010", "ARC011", "ARC012", "ARC013", "ARC014", "ARC015", "ARC016", "ARC017", "CPX001",
    "CPX002", "CPX003", "CPX004", "CPX005", "CPX006", "CPX007", "CPX008", "CPX009", "CPX010",
    "FWK001", "FWK002", "FWK003", "FWK004", "FWK005", "FWK006", "IDM001", "IDM002", "IDM003",
    "IDM004", "IDM005", "IDM006", "IDM007", "IDM008", "IDM009", "IDM010", "IDM011", "IMP001",
    "IMP002", "IMP003", "IMP004", "LAY001", "LAY002", "LAY003", "LAY004", "LAY005", "LAY006",
    "LAY007", "LAY008", "LAY009", "LAY010", "LAY011", "LAY012", "LAY013", "MET001", "MET002",
    "MET004", "MET005", "MET006", "MET007", "MOD001", "MOD002", "MOD003", "MOD004", "MOD005",
    "MOD006", "MOD007", "MOD008", "MOD009", "MOD010", "MOD011", "MOD012", "MOD013", "TST001",
    "TST002", "TST003", "TST004", "TST005", "TST006", "TST007", "TST008", "TST009", "TST010",
    "TST011", "TST012", "TST013", "TST014", "TST015", "TST016", "TST017", "TST018", "TYP001",
    "TYP002", "TYP003", "TYP004", "TYP005", "TYP006", "TYP007", "TYP008", "TYP009", "TYP010",
    "TYP011", "VIS001", "VIS002", "VIS003", "VIS004", "VIS005", "VIS006", "VIS007", "VIS008",
    "VIS009", "VIS010", "VIS011", "VIS012",
];

/// Source rules that also read test modules, because their finding is not about test quality.
pub const TEST_SOURCE_RULES: [&str; 1] = ["MET006"];

/// The fact in `cell`, built by `build` for the first rule that asks.
///
/// Project-wide rules run in parallel and builders run in parallel too. A
/// builder inside `OnceLock::get_or_init` could let its waiting worker steal
/// another rule that asks for the same fact, which would wait for itself. So the
/// fact is built outside the cell; two rules asking at once may both build it,
/// and the first stored wins. The dispatch builds the facts its rules read
/// beforehand, so that only happens for a fact it did not know about.
pub(crate) fn shared_fact<T>(cell: &std::sync::OnceLock<T>, build: impl FnOnce() -> T) -> &T {
    if let Some(fact) = cell.get() {
        return fact;
    }
    let built = build();
    cell.get_or_init(|| built)
}

/// Whether any of `rules` has one of `codes`.
pub(crate) fn reads_fact(rules: &[&CatalogRule], codes: &[&str]) -> bool {
    rules.iter().any(|rule| codes.contains(&rule.code.as_str()))
}

/// The project-wide facts rules read besides their source.
#[derive(Clone, Copy)]
pub struct Project<'a> {
    pub contracts: &'a Contracts<'a>,
    pub targets: &'a PythonTargets,
    pub roots: &'a [String],
}

/// The source a rule decides on, and the policy that applies to it.
pub struct RuleInput<'a> {
    pub rule: &'a CatalogRule,
    pub source: &'a SourceFile,
    pub parsed: &'a ParsedSource,
    pub contracts: &'a Contracts<'a>,
    pub targets: &'a PythonTargets,
    pub roots: &'a [String],
}

/// The parts of a finding that differ between rules.
pub struct Finding {
    pub message: String,
    pub line: usize,
    pub column: usize,
    pub end_line: Option<usize>,
    pub end_column: Option<usize>,
    pub expected: Value,
    pub hint: String,
    pub fix: Option<Value>,
}

impl RuleInput<'_> {
    /// The 1-based line and 1-based column of an offset, as findings report them.
    pub fn place(&self, offset: TextSize) -> (usize, usize) {
        let (line, column) = self.parsed.text.position(usize::from(offset));
        (line, column + 1)
    }

    pub fn violation(&self, finding: Finding) -> Violation {
        Violation {
            code: self.rule.code.clone(),
            rule: self.rule.name.clone(),
            category: self.rule.category.clone(),
            severity: self.rule.default_severity.clone(),
            message: finding.message,
            path: self.source.path.clone(),
            line: Some(finding.line),
            column: Some(finding.column),
            end_line: finding.end_line.or(Some(finding.line)),
            end_column: finding.end_column,
            source_module: Some(self.source.module.clone()),
            target_module: None,
            import_chain: Vec::new(),
            feature: None,
            layer: None,
            edge: None,
            expected: finding.expected,
            hint: Some(finding.hint),
            fix: finding.fix,
        }
    }
}

pub fn check(
    rule: &CatalogRule,
    source: &SourceFile,
    parsed: &ParsedSource,
    project: Project<'_>,
) -> Vec<Violation> {
    let input = RuleInput {
        rule,
        source,
        parsed,
        contracts: project.contracts,
        targets: project.targets,
        roots: project.roots,
    };
    match rule.code.as_str() {
        "CPX002" => call_arguments::check(&input),
        "CPX003" => parameters::check(&input),
        "CPX005" => conditional_expressions::check(&input),
        "CPX006" => comprehensions::check(&input),
        "CPX007" => constructors::check(&input),
        "CPX010" => constructors::check_parameters(&input),
        "CPX008" => call_receivers::check(&input),
        "FWK001" => secret_settings::check(&input),
        "FWK002" => providers::check(&input),
        "FWK006" => pydantic_models::check(&input),
        "IDM001" => assignments::check(&input),
        "IDM002" => type_dispatch::check(&input),
        "IDM003" => callables::check(&input),
        "IDM004" => aliases::check(&input),
        "IDM005" => interface_docstrings::check(&input),
        "IDM006" => broad_excepts::check(&input),
        "IDM007" => narrowing_asserts::check(&input),
        "IDM008" => loop_collections::check(&input),
        "IDM010" => unpacking::conditional(&input),
        "IDM011" => unpacking::implicit(&input),
        "LAY002" => headers::check_docstring(&input),
        "LAY004" => definition_order::check(&input),
        "LAY006" => call_order::check(&input),
        "LAY008" => constants::check(&input),
        "LAY010" => exports::check_reexports(&input),
        "LAY011" => headers::check_logger(&input),
        "LAY012" => redundant_comments::check(&input),
        "MET006" => tool_suppressions::check(&input),
        "MOD003" => discriminators::check(&input),
        "MOD004" => enum_styles::check(&input),
        "MOD005" => stateful_dataclasses::check(&input),
        "MOD006" => dataclass_options::check(&input),
        "MOD007" => project_bases::check(&input),
        "MOD008" => domain_exceptions::check(&input),
        "MOD010" => durations::check(&input),
        "MOD011" => frozen_collections::check(&input),
        "MOD012" => parallel_fields::check(&input),
        "TYP001" => headers::check_forbidden_future(&input),
        "TYP002" => headers::check_redundant_future(&input),
        "TYP003" => none_defaults::check(&input),
        "TYP004" => context_managers::check(&input),
        "TYP006" => annotation_quotes::check(&input),
        "TYP007" => tuples::check(&input),
        "TYP009" => dict_returns::check(&input),
        "TYP008" => generic_syntax::check(&input),
        "TYP011" => kwargs::check(&input),
        "VIS003" => exports::check_dunder_all(&input),
        "VIS006" => delegates::check(&input),
        "VIS007" => private_definitions::check(&input),
        "VIS008" => reexport_convention::check(&input),
        _ => Vec::new(),
    }
}

#[cfg(test)]
mod tests {
    use super::shared_fact;
    use crate::checker::with_analysis_pool;
    use rayon::prelude::*;
    use std::sync::OnceLock;

    #[test]
    fn rules_asking_in_parallel_for_a_fact_built_in_parallel_share_one_value() {
        let fact: OnceLock<u64> = OnceLock::new();

        let addresses: Vec<usize> = with_analysis_pool(|| {
            (0..256)
                .into_par_iter()
                .map(|_| {
                    let value = shared_fact(&fact, || (0..10_000u64).into_par_iter().sum());
                    std::ptr::from_ref(value).addr()
                })
                .collect()
        })
        .expect("the pool starts");

        assert!(addresses.windows(2).all(|pair| pair[0] == pair[1]));
        assert_eq!(fact.get(), Some(&49_995_000));
    }
}
