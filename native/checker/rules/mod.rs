//! Ported rules. Each keeps the code, messages and payload of its Python original.
mod aliases;
mod annotated;
mod annotation_quotes;
mod assignments;
mod boolean_conditions;
mod branch_statements;
mod broad_suppress;
mod call_arguments;
mod call_order;
mod call_receivers;
mod comprehensions;
mod conditional_expressions;
mod constants;
mod constructors;
mod context_managers;
mod dataclass_options;
pub mod definition_order;
pub mod dependencies;
mod dict_returns;
mod discriminators;
mod domain_exceptions;
mod durations;
mod enum_styles;
mod exclusive_flags;
mod explicit_else;
mod exports;
mod forbidden_comments;
pub(crate) use domain_exceptions::is_builtin_exception;
pub(crate) use exports::explicit_exports;
mod frozen_collections;
mod generic_syntax;
pub mod guidance;
mod headers;
mod inline_dict_lookup;
pub(in crate::checker) mod integrations;
mod local_helpers;
mod loop_collections;
mod narrowing_asserts;
mod nested_classes;
mod none_defaults;
mod numeric_factors;
mod optional_collections;
mod parallel_fields;
mod parameters;
mod private_definitions;
mod project_bases;
mod redundant_comments;
mod reexport_convention;
mod self_returns;
mod stateful_dataclasses;
pub mod structure;
pub mod testing;
mod tool_suppressions;
mod tuples;
mod type_aliases;
mod type_dispatch;
mod unpacking;

use super::analysis::bindings::FileBindings;
use super::analysis::python_target::PythonTargets;
use super::contracts::Contracts;
use super::files::SourceFile;
use super::meta::META_RULES;
use super::settings::CatalogRule;
use super::source::ParsedSource;
use super::violation::Violation;
use integrations::{
    fastapi::{route_contracts, router_names},
    fastapi_canon::empty_response,
    pydantic::{adapter_names, settings},
};
use ruff_text_size::TextSize;
use serde_json::Value;

pub const PORTED: [&str; 169] = [
    "docs/excess-document-words",
    "docs/excess-instruction-words",
    "docs/excess-paragraph-words",
    "docs/missing-document-budget",
    "architecture/forbidden-layer-dependency",
    "architecture/cross-feature-import",
    "architecture/import-cycle",
    "architecture/shared-imports-feature",
    "architecture/composition-root-leak",
    "api/forbidden-module-import",
    "api/missing-facade-export",
    "architecture/member-boundary",
    "architecture/undeclared-member-dependency",
    "architecture/unknown-layer",
    "architecture/unclassified-module",
    "architecture/uncovered-source",
    "api/missing-required-module",
    "architecture/forbidden-importer",
    "api/forbidden-symbol-import",
    "architecture/eager-optional-import",
    "complexity/excess-attribute-depth",
    "complexity/forbidden-generator-unpacking",
    "complexity/inline-aggregate-argument",
    "complexity/inline-await-argument",
    "complexity/inline-comprehension-argument",
    "complexity/inline-conditional-argument",
    "complexity/excess-positional-parameters",
    "complexity/duplicate-function",
    "complexity/forbidden-nested-conditional",
    "complexity/repeated-numeric-factor",
    "complexity/excess-boolean-terms",
    "complexity/excess-boolean-nesting",
    "complexity/excess-branch-statements",
    "complexity/excess-comprehension-steps",
    "complexity/excess-constructor-decisions",
    "complexity/inline-constructor-receiver",
    "complexity/duplicate-parameter-group",
    "complexity/excess-constructor-parameters",
    "pydantic/prefer-copy-replace",
    "pydantic/prefer-secret-type",
    "dishka/redundant-provider",
    "fastapi-canon/contract-in-router",
    "fastapi-canon/prefer-empty-response",
    "fastapi/missing-route-contract",
    "fastapi/redundant-router-name",
    "pydantic/prefer-model",
    "pydantic/prefer-settings",
    "pydantic/mutable-field-in-frozen-model",
    "fastapi-canon/redundant-server-name",
    "fastapi-canon/redundant-channel-name",
    "typing/duplicate-annotated-type",
    "modeling/duplicate-str-enum",
    "modeling/discriminator-name-convention",
    "modeling/misplaced-discriminator",
    "modeling/mutually-exclusive-boolean-parameters",
    "pydantic/type-adapter-naming-convention",
    "idioms/bundled-instance-assignment",
    "idioms/prefer-explicit-else",
    "idioms/prefer-match-type-dispatch",
    "idioms/redundant-name-alias",
    "idioms/duplicate-narrowing-assert",
    "idioms/loop-invariant-collection",
    "idioms/redundant-getattr",
    "idioms/conditional-dict-unpacking",
    "idioms/inline-dict-lookup",
    "modeling/excess-literal-key-lookups",
    "modeling/parallel-mapping-fields",
    "typing/implicit-keyword-contract",
    "typing/prefer-named-mapping-key",
    "typing/prefer-narrow-string-parameter",
    "modeling/prefer-str-enum-dispatch",
    "typing/untyped-dict-field",
    "typing/untyped-dict-return",
    "api/excess-package-import-paths",
    "complexity/excess-module-imports",
    "layout/import-style-convention",
    "api/prefer-facade-import",
    "layout/module-name-convention",
    "layout/module-docstring-convention",
    "layout/definition-order",
    "layout/misplaced-static-helper",
    "layout/misplaced-local-helper",
    "layout/callee-before-caller",
    "layout/file-name-convention",
    "layout/misplaced-private-constant",
    "layout/redundant-module-name",
    "layout/duplicate-module-prefix",
    "layout/excess-module-name-parts",
    "api/reexport-only-module",
    "layout/misplaced-module-logger",
    "layout/module-logger-name-convention",
    "layout/redundant-comment",
    "layout/forbidden-comment",
    "layout/forbidden-nested-class",
    "layout/forbidden-docstring",
    "layout/workspace-layout-convention",
    "meta/unused-suppression",
    "meta/missing-suppression-reason",
    "meta/missing-rule-policy",
    "meta/unknown-project-rule-package",
    "meta/unused-project-rule-exclusion",
    "meta/empty-project-rule-scope",
    "meta/empty-project-rule-target",
    "meta/uncovered-package-facade",
    "meta/missing-tool-suppression-reason",
    "meta/unused-allowance",
    "modeling/redundant-str-enum-value",
    "modeling/forbidden-class-affix",
    "modeling/prefer-str-enum-alias",
    "modeling/prefer-str-enum-discriminator",
    "modeling/str-enum-value-convention",
    "modeling/dataclass-field-mutation",
    "modeling/missing-dataclass-option",
    "modeling/prefer-project-base-class",
    "modeling/prefer-domain-exception",
    "modeling/duplicate-class-name",
    "modeling/implicit-duration-unit",
    "modeling/mutable-field-in-frozen-dataclass",
    "modeling/parallel-record-fields",
    "modeling/prefer-error-name",
    "tests/misplaced-test",
    "tests/private-access",
    "tests/forbidden-test-import",
    "tests/forbidden-mock",
    "tests/string-patch-target",
    "tests/excess-patches",
    "tests/missing-outcome-check",
    "tests/vacuous-assertion",
    "tests/opaque-assertion",
    "tests/unbounded-wait",
    "tests/independent-case-loop",
    "tests/bundled-exception-cases",
    "tests/missing-await-assertion",
    "tests/nondeterministic-data",
    "tests/missing-skip-reason",
    "tests/duplicate-test-double",
    "tests/missing-mock-spec",
    "tests/stubbed-subject",
    "tests/fixture-shadowing",
    "tests/missing-case-id",
    "tests/redundant-parametrization",
    "tests/parameter-dependent-branch",
    "tests/inline-cleanup",
    "tests/echoed-expectation",
    "tests/real-time-wait",
    "tests/elapsed-time-assertion",
    "typing/forbidden-future-annotations",
    "typing/redundant-future-annotations",
    "idioms/fallback-on-falsy-value",
    "typing/redundant-optional-collection",
    "idioms/forbidden-broad-suppress",
    "typing/deprecated-async-contextmanager-return",
    "typing/duplicate-literal-type",
    "typing/prefer-unquoted-annotations",
    "modeling/anonymous-tuple-record",
    "typing/prefer-inline-type-parameters",
    "typing/prefer-self-return",
    "typing/prefer-type-statement",
    "modeling/anonymous-dict-return",
    "typing/literal-duplicates-enum",
    "visibility/prefer-private-symbol",
    "api/misplaced-dunder-all",
    "visibility/foreign-private-access",
    "visibility/redundant-private-delegate",
    "complexity/excess-private-definitions",
    "complexity/unused-definition",
    "api/reexport-convention",
    "api/deep-reexport",
    "api/foreign-reexport",
];

/// Rules that take exceptions only from scoped `ignore` entries: an inline suppression,
/// itself a comment, would excuse the code where the reason belongs in the configuration.
pub const CONFIG_ONLY_RULES: [&str; 1] = ["layout/forbidden-comment"];

/// Source rules that also read test modules, because their finding is not about test quality.
pub const TEST_SOURCE_RULES: [&str; 3] = [
    "meta/missing-tool-suppression-reason",
    "layout/forbidden-comment",
    "layout/forbidden-nested-class",
];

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

/// Whether a finding of the rule depends only on its own file and the configuration.
///
/// [`check`] hands a rule nothing else. The other groups read the whole project,
/// except for the structure rules that are known not to.
pub(crate) fn reads_one_file(code: &str) -> bool {
    let groups: [&[&str]; 4] = [
        &META_RULES,
        &dependencies::IMPORT_RULES,
        &structure::STRUCTURE_RULES,
        &testing::TEST_RULES,
    ];
    let reads_project = groups.iter().any(|group| group.contains(&code));
    structure::SINGLE_FILE_RULES.contains(&code) || (PORTED.contains(&code) && !reads_project)
}

/// The project-wide facts rules read besides their source.
#[derive(Clone, Copy)]
pub struct Project<'a> {
    pub contracts: &'a Contracts<'a>,
    pub targets: &'a PythonTargets,
}

/// The source a rule decides on, and the policy that applies to it.
pub struct RuleInput<'a> {
    pub rule: &'a CatalogRule,
    pub source: &'a SourceFile,
    pub parsed: &'a ParsedSource,
    pub bindings: &'a FileBindings<'a>,
    pub contracts: &'a Contracts<'a>,
    pub targets: &'a PythonTargets,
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

/// The role assigned by project discovery, including custom test roots.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum FileKind {
    Production,
    Test,
}

pub fn check<'a>(
    rule: &'a CatalogRule,
    source: &'a SourceFile,
    bindings: &'a FileBindings<'a>,
    project: Project<'a>,
    kind: FileKind,
) -> Vec<Violation> {
    let input = RuleInput {
        rule,
        source,
        parsed: bindings.parsed,
        bindings,
        contracts: project.contracts,
        targets: project.targets,
    };
    match rule.code.as_str() {
        "complexity/forbidden-generator-unpacking" => call_arguments::generator_unpacking(&input),
        "complexity/inline-aggregate-argument" => {
            call_arguments::check(&input, call_arguments::Kind::Aggregate)
        }
        "complexity/inline-await-argument" => {
            call_arguments::check(&input, call_arguments::Kind::Await)
        }
        "complexity/inline-comprehension-argument" => {
            call_arguments::check(&input, call_arguments::Kind::Comprehension)
        }
        "complexity/inline-conditional-argument" => {
            call_arguments::check(&input, call_arguments::Kind::Conditional)
        }
        "complexity/repeated-numeric-factor" => numeric_factors::check(&input),
        "complexity/forbidden-nested-conditional" => conditional_expressions::check(&input),
        "complexity/excess-boolean-terms" => {
            boolean_conditions::check(&input, boolean_conditions::Metric::Terms)
        }
        "complexity/excess-boolean-nesting" => {
            boolean_conditions::check(&input, boolean_conditions::Metric::Nesting)
        }
        "complexity/excess-branch-statements" => branch_statements::check(&input),
        "complexity/excess-comprehension-steps" => comprehensions::check(&input),
        "complexity/excess-constructor-decisions" => constructors::check(&input),
        "complexity/inline-constructor-receiver" => call_receivers::check(&input),
        "pydantic/prefer-secret-type" => settings::check(&input),
        "fastapi-canon/redundant-server-name" => integrations::fastapi_canon::names::check(&input),
        "fastapi-canon/redundant-channel-name" => integrations::fastapi_canon::names::check(&input),
        "typing/duplicate-annotated-type" => annotated::check(&input),
        "modeling/mutually-exclusive-boolean-parameters" => exclusive_flags::check(&input),
        "pydantic/type-adapter-naming-convention" => adapter_names::check(&input),
        "fastapi-canon/prefer-empty-response" => empty_response::check(&input),
        "fastapi/missing-route-contract" => route_contracts::check(&input),
        "fastapi/redundant-router-name" => router_names::check(&input),
        "idioms/bundled-instance-assignment" => assignments::check(&input),
        "idioms/prefer-explicit-else" => explicit_else::check(&input),
        "idioms/prefer-match-type-dispatch" => type_dispatch::check(&input),
        "idioms/redundant-name-alias" => aliases::check(&input),
        "idioms/duplicate-narrowing-assert" => narrowing_asserts::check(&input),
        "idioms/loop-invariant-collection" => loop_collections::check(&input),
        "idioms/conditional-dict-unpacking" => unpacking::conditional(&input),
        "idioms/inline-dict-lookup" => inline_dict_lookup::check(&input),
        "layout/module-docstring-convention" => headers::check_docstring(&input),
        "layout/definition-order" => definition_order::check(&input),
        "layout/callee-before-caller" => call_order::check(&input),
        "layout/misplaced-private-constant" => constants::check(&input),
        "layout/misplaced-local-helper" => local_helpers::check(&input),
        "api/reexport-only-module" => exports::check_reexports(&input),
        "layout/misplaced-module-logger" => headers::check_logger(&input),
        "layout/module-logger-name-convention" => headers::check_logger_name(&input),
        "layout/redundant-comment" => redundant_comments::check(&input),
        "layout/forbidden-comment" => forbidden_comments::check(&input),
        "layout/forbidden-nested-class" => nested_classes::check(&input, kind),
        "meta/missing-tool-suppression-reason" => tool_suppressions::check(&input),
        "modeling/prefer-str-enum-discriminator" => discriminators::check(&input),
        "modeling/str-enum-value-convention" => enum_styles::check(&input),
        "modeling/dataclass-field-mutation" => stateful_dataclasses::check(&input),
        "modeling/prefer-project-base-class" => project_bases::check(&input),
        "modeling/prefer-domain-exception" => domain_exceptions::check(&input),
        "modeling/implicit-duration-unit" => durations::check(&input),
        "modeling/mutable-field-in-frozen-dataclass" => frozen_collections::check(&input),
        "modeling/parallel-record-fields" => parallel_fields::check(&input),
        "typing/forbidden-future-annotations" => headers::check_forbidden_future(&input),
        "typing/redundant-future-annotations" => headers::check_redundant_future(&input),
        "idioms/fallback-on-falsy-value" => none_defaults::check(&input),
        "typing/redundant-optional-collection" => optional_collections::check(&input),
        "idioms/forbidden-broad-suppress" => broad_suppress::check(&input),
        "typing/deprecated-async-contextmanager-return" => context_managers::check(&input),
        "typing/prefer-unquoted-annotations" => annotation_quotes::check(&input),
        "modeling/anonymous-tuple-record" => tuples::check(&input),
        "typing/prefer-inline-type-parameters" => generic_syntax::check(&input),
        "typing/prefer-type-statement" => type_aliases::check(&input),
        "pydantic/prefer-copy-replace" => integrations::pydantic::copies::check(&input),
        "api/misplaced-dunder-all" => exports::check_dunder_all(&input),
        "complexity/excess-private-definitions" => private_definitions::check(&input),
        "api/reexport-convention" => reexport_convention::check(&input),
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
