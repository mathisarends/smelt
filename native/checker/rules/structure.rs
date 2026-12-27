//! Rules over the module inventory and its place in the architecture.
mod attribute_reflection;
mod class_names;
mod coverage;
mod declared_public;
mod deep_reexports;
mod delegates;
mod discriminator_names;
mod discriminator_positions;
mod docstrings;
mod documents;
mod duplicate_enums;
mod duplicate_functions;
mod enum_values;
mod error_names;
mod file_naming;
mod foreign_reexports;
mod import_style;
mod instructions;
mod key_lookups;
pub(super) mod keyword_contracts;
mod layout;
mod literal_aliases;
mod literal_types;
mod mapping_keys;
mod members;
mod module_symbols;
pub(super) mod naming;
mod narrow_strings;
mod navigation;
mod open_mappings;
pub mod package_imports;
mod paragraphs;
mod parallel_mappings;
mod parameter_groups;
mod private_access;
mod protocols;
mod required_modules;
mod str_dispatch;
mod test_location;
mod untyped_fields;
mod untyped_returns;
mod words;
mod workspace_layout;

use super::integrations::{
    dishka::providers,
    fastapi_canon::contract_in_router,
    pydantic::{environment_reads, frozen, models},
};
use super::{dataclass_options, dict_returns, self_returns};
use crate::checker::analysis::architecture::ArchitectureModel;
use crate::checker::analysis::coverage::Coverage;
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::discriminated_unions::{DiscriminatedUnion, discriminated_unions};
use crate::checker::analysis::members::MemberUsageIndex;
use crate::checker::analysis::namespace::project_namespaces;
use crate::checker::analysis::python_target::PythonTargets;
use crate::checker::analysis::test_syntax::{self, TestModule};
use crate::checker::analysis::workspace::entry_point_objects;
use crate::checker::config::{FileNaming, Project, TestPolicy};
use crate::checker::contracts::Contracts;
use crate::checker::files::{FileIndex, SourceFile};
use crate::checker::patterns::PathPattern;
use crate::checker::profile;
use crate::checker::rules::{reads_fact, shared_fact};
use crate::checker::settings::CatalogRule;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
pub use declared_public::stale as stale_public_symbols;
pub(in crate::checker) use documents::{briefs as document_briefs, unmatched as unmatched_budgets};
pub(super) use naming::{module_name_parts, named};
use rayon::prelude::*;
use serde_json::Value;
use std::sync::OnceLock;

pub const STRUCTURE_RULES: [&str; 56] = [
    "modeling/anonymous-dict-return",
    "complexity/excess-constructor-parameters",
    "complexity/excess-positional-parameters",
    "dishka/redundant-provider",
    "visibility/redundant-private-delegate",
    "docs/excess-document-words",
    "docs/excess-instruction-words",
    "docs/excess-paragraph-words",
    "docs/missing-document-budget",
    "architecture/unknown-layer",
    "architecture/unclassified-module",
    "architecture/uncovered-source",
    "api/missing-required-module",
    "complexity/excess-attribute-depth",
    "modeling/duplicate-str-enum",
    "modeling/missing-dataclass-option",
    "modeling/discriminator-name-convention",
    "modeling/misplaced-discriminator",
    "complexity/duplicate-function",
    "complexity/duplicate-parameter-group",
    "complexity/unused-definition",
    "fastapi-canon/contract-in-router",
    "pydantic/mutable-field-in-frozen-model",
    "pydantic/prefer-model",
    "pydantic/prefer-settings",
    "idioms/redundant-getattr",
    "layout/import-style-convention",
    "api/prefer-facade-import",
    "layout/module-name-convention",
    "layout/misplaced-static-helper",
    "layout/file-name-convention",
    "layout/redundant-module-name",
    "layout/excess-module-name-parts",
    "layout/workspace-layout-convention",
    "modeling/redundant-str-enum-value",
    "modeling/forbidden-class-affix",
    "modeling/duplicate-class-name",
    "modeling/prefer-error-name",
    "modeling/excess-literal-key-lookups",
    "modeling/parallel-mapping-fields",
    "modeling/prefer-str-enum-alias",
    "tests/misplaced-test",
    "typing/duplicate-literal-type",
    "typing/implicit-keyword-contract",
    "typing/prefer-named-mapping-key",
    "typing/prefer-narrow-string-parameter",
    "typing/prefer-self-return",
    "typing/untyped-dict-field",
    "typing/untyped-dict-return",
    "typing/literal-duplicates-enum",
    "modeling/prefer-str-enum-dispatch",
    "visibility/prefer-private-symbol",
    "visibility/foreign-private-access",
    "api/deep-reexport",
    "api/foreign-reexport",
    "layout/forbidden-docstring",
];

/// Structure rules that check both discovered tests and test support.
pub const TEST_SOURCE_RULES: [&str; 3] = [
    "api/prefer-facade-import",
    "layout/forbidden-docstring",
    "layout/import-style-convention",
];

/// Structure rules that use discovered tests alone for placement or usage evidence.
pub const TEST_READING_RULES: [&str; 4] = [
    "complexity/unused-definition",
    "layout/misplaced-static-helper",
    "tests/misplaced-test",
    "visibility/prefer-private-symbol",
];

/// Structure rules that decide each finding from one file or its name. Other modules
/// change at most the hint and the fix, so a module the check does not know adds no finding.
pub const SINGLE_FILE_RULES: [&str; 10] = [
    "docs/excess-document-words",
    "docs/excess-paragraph-words",
    "docs/missing-document-budget",
    "layout/excess-module-name-parts",
    "layout/file-name-convention",
    "layout/module-name-convention",
    "layout/redundant-module-name",
    "modeling/forbidden-class-affix",
    "modeling/prefer-error-name",
    "typing/prefer-self-return",
];

/// The project-wide facts the structure rules read.
pub struct StructureContext<'a> {
    pub canonical_owners: &'a std::collections::HashSet<String>,
    pub files: &'a FileIndex,
    pub model: &'a ArchitectureModel<'a>,
    pub contracts: &'a Contracts<'a>,
    pub sources: &'a [(&'a SourceFile, &'a ParsedSource)],
    /// Every discovered test, including those excluded from test-quality rules.
    pub tests: &'a [(&'a SourceFile, &'a ParsedSource)],
    /// Discovered tests and test support, for conventions independent of test collection.
    pub test_sources: &'a [(&'a SourceFile, &'a ParsedSource)],
    pub test_roots: &'a [String],
    pub forbidden_names: &'a [String],
    pub file_naming: &'a FileNaming,
    /// The max of the root `docs/excess-instruction-words` entry.
    pub max_instruction_words: Option<u64>,
    pub max_paragraph_words: Option<u64>,
    pub project: &'a Project,
    /// The declared minimum Python version of each source.
    pub targets: &'a PythonTargets,
    pub test_policy: &'a TestPolicy,
    /// Whether `architecture/uncovered-source` guards the whole run.
    pub strict_coverage: bool,
    /// The strict coverage of the run, which its report reads as well.
    pub coverage: &'a OnceLock<Coverage>,
    /// Tests the test-quality rules exempt; they still count as use evidence.
    pub quality_exclude: &'a [PathPattern],
    pub member_usage: OnceLock<MemberUsageIndex<'a>>,
    pub test_modules: OnceLock<Vec<TestModule<'a>>>,
    pub definitions: OnceLock<Definitions<'a>>,
    pub discriminated_unions: OnceLock<Vec<DiscriminatedUnion<'a>>>,
}

/// The rules that read each lazily built fact, which `prepare` builds first.
const MEMBER_USAGE_RULES: [&str; 3] = [
    "complexity/unused-definition",
    "layout/misplaced-static-helper",
    "visibility/prefer-private-symbol",
];
const TEST_MODULE_RULES: [&str; 1] = ["visibility/prefer-private-symbol"];
const DEFINITION_RULES: [&str; 18] = [
    "modeling/anonymous-dict-return",
    "complexity/excess-constructor-parameters",
    "complexity/excess-positional-parameters",
    "modeling/missing-dataclass-option",
    "dishka/redundant-provider",
    "pydantic/prefer-model",
    "visibility/redundant-private-delegate",
    "modeling/discriminator-name-convention",
    "modeling/misplaced-discriminator",
    "modeling/duplicate-str-enum",
    "modeling/excess-literal-key-lookups",
    "modeling/parallel-mapping-fields",
    "modeling/prefer-str-enum-alias",
    "typing/implicit-keyword-contract",
    "typing/prefer-named-mapping-key",
    "typing/prefer-self-return",
    "typing/untyped-dict-field",
    "typing/untyped-dict-return",
];

const UNION_RULES: [&str; 2] = [
    "modeling/discriminator-name-convention",
    "modeling/misplaced-discriminator",
];

impl<'a> StructureContext<'a> {
    /// Build the facts `rules` read, in parallel, before the rules run.
    fn prepare(&self, rules: &[&CatalogRule]) {
        rayon::join(
            || reads_fact(rules, &MEMBER_USAGE_RULES).then(|| self.member_usage()),
            || {
                rayon::join(
                    || reads_fact(rules, &TEST_MODULE_RULES).then(|| self.test_modules()),
                    || reads_fact(rules, &DEFINITION_RULES).then(|| self.definitions()),
                )
            },
        );
        if reads_fact(rules, &UNION_RULES) {
            self.discriminated_unions();
        }
    }

    /// Built once, for the first rule that asks.
    fn member_usage(&self) -> &MemberUsageIndex<'a> {
        shared_fact(&self.member_usage, || {
            let namespaces = project_namespaces(self.sources, &self.files.packages);
            let entry_points = entry_point_objects(self.files);
            MemberUsageIndex::new(self.sources, self.tests, namespaces, &entry_points)
        })
    }

    /// What the project's top-level names are defined as.
    pub(super) fn definitions(&self) -> &Definitions<'a> {
        shared_fact(&self.definitions, || Definitions::new(self.sources))
    }

    /// The unions whose members one field tells apart.
    pub(super) fn discriminated_unions(&self) -> &[DiscriminatedUnion<'a>] {
        shared_fact(&self.discriminated_unions, || {
            discriminated_unions(self.definitions(), self.sources)
        })
    }

    /// The analyzed tests outside `tests.quality_exclude`.
    fn test_modules(&self) -> &[TestModule<'a>] {
        shared_fact(&self.test_modules, || {
            let tests: Vec<_> = self
                .tests
                .iter()
                .copied()
                .filter(|(test, _)| {
                    !self
                        .quality_exclude
                        .iter()
                        .any(|item| item.matches(&test.path))
                })
                .collect();
            test_syntax::analyze(self.sources, &tests)
        })
    }
}

/// The parts of a structure finding that differ between rules.
#[derive(Default)]
pub(super) struct StructureFinding {
    pub(super) message: String,
    pub(super) path: String,
    /// The 1-based line and column of a finding inside a file.
    pub(super) position: Option<(usize, usize)>,
    pub(super) end_line: Option<usize>,
    pub(super) end_column: Option<usize>,
    /// A finding on a line that reports no column.
    pub(super) column_less: bool,
    pub(super) source_module: Option<String>,
    pub(super) target_module: Option<String>,
    pub(super) feature: Option<String>,
    pub(super) layer: Option<String>,
    pub(super) expected: Value,
    pub(super) hint: String,
    pub(super) fix: Option<Value>,
}

/// All enabled findings, in the order of `rules`.
///
/// The rules run in parallel and share the context's lazily built facts.
pub fn findings<'r>(
    rules: &[&'r CatalogRule],
    context: &StructureContext<'_>,
    enabled: impl Fn(&'r CatalogRule, &str, &str) -> bool + Sync,
) -> Result<Vec<Violation>, String> {
    context.prepare(rules);
    let per_rule: Vec<Result<Vec<Violation>, String>> = rules
        .par_iter()
        .map(|rule| rule_findings(rule, rules, context, &enabled))
        .collect();
    let mut found = Vec::new();
    for raised in per_rule {
        found.extend(raised?);
    }
    found.extend(open_mappings::declarations(rules, context, enabled));
    Ok(found)
}

fn rule_findings<'r>(
    rule: &'r CatalogRule,
    rules: &[&'r CatalogRule],
    context: &StructureContext<'_>,
    enabled: &(impl Fn(&'r CatalogRule, &str, &str) -> bool + Sync),
) -> Result<Vec<Violation>, String> {
    let _span = profile::span(format!("rule {}", rule.code));
    let mut found = Vec::new();
    {
        let raised = match rule.code.as_str() {
            "modeling/anonymous-dict-return" => dict_returns::check(context),
            "dishka/redundant-provider" => providers::check(context),
            "visibility/redundant-private-delegate" => delegates::check(context),
            "architecture/unknown-layer" => layout::check_unknown_layers(context),
            "architecture/unclassified-module" => layout::check_unclassified(context),
            "architecture/uncovered-source" => coverage::check(context)?,
            "api/missing-required-module" => required_modules::check(context),
            "complexity/excess-attribute-depth" => navigation::check(context),
            "complexity/excess-positional-parameters" => super::parameters::check(context),
            "complexity/excess-constructor-parameters" => {
                super::constructors::check_parameters(context)
            }
            "modeling/duplicate-str-enum" => duplicate_enums::check(context),
            "modeling/missing-dataclass-option" => dataclass_options::check(context),
            "modeling/discriminator-name-convention" => discriminator_names::check(context),
            "modeling/misplaced-discriminator" => discriminator_positions::check(context),
            "complexity/duplicate-function" => duplicate_functions::check(context),
            "complexity/duplicate-parameter-group" => parameter_groups::check(context),
            "docs/excess-document-words" => documents::check(context),
            "docs/missing-document-budget" => documents::missing(context),
            "docs/excess-paragraph-words" => paragraphs::check(context),
            "docs/excess-instruction-words" => instructions::check(context),
            "fastapi-canon/contract-in-router" => {
                let mut findings = contract_in_router::check_models(context);
                findings.extend(contract_in_router::check_errors(context));
                findings
            }
            "pydantic/mutable-field-in-frozen-model" => frozen::check(context),
            "pydantic/prefer-model" => models::check(context),
            "pydantic/prefer-settings" => environment_reads::check(context),
            "idioms/redundant-getattr" => attribute_reflection::check(context),
            "layout/import-style-convention" => import_style::check(context),
            "api/prefer-facade-import" => package_imports::check(context),
            "layout/module-name-convention" => {
                let mut findings = naming::check_forbidden_names(context);
                findings.extend(naming::check_private_modules(context));
                findings
            }
            "layout/misplaced-static-helper" => members::check_static_helpers(context),
            "complexity/unused-definition" => declared_public::undeclared(
                members::check_unused_definitions(context),
                context.contracts,
            ),
            "layout/file-name-convention" => file_naming::check(context),
            "layout/redundant-module-name" => naming::check_redundant_names(context),
            "layout/excess-module-name-parts" => naming::check_name_parts(context),
            "layout/workspace-layout-convention" => workspace_layout::check(context)?,
            "modeling/redundant-str-enum-value" => enum_values::check(context),
            "modeling/forbidden-class-affix" => naming::check_class_affixes(context),
            "modeling/duplicate-class-name" => class_names::check(context),
            "modeling/prefer-error-name" => error_names::check(context),
            "modeling/prefer-str-enum-alias" => literal_aliases::check(context),
            "tests/misplaced-test" => test_location::check(context),
            "modeling/excess-literal-key-lookups" => key_lookups::check(context),
            "modeling/parallel-mapping-fields" => parallel_mappings::check(context),
            "typing/implicit-keyword-contract" => keyword_contracts::check(context),
            "typing/prefer-named-mapping-key" => mapping_keys::check(context),
            "typing/prefer-narrow-string-parameter" => narrow_strings::check(context),
            "modeling/prefer-str-enum-dispatch" => {
                let narrow = rules
                    .iter()
                    .copied()
                    .find(|other| other.code == "typing/prefer-narrow-string-parameter");
                let narrows = |file: &SourceFile| {
                    narrow.is_some_and(|narrow| enabled(narrow, &file.module, &file.path))
                };
                str_dispatch::check(context, &narrows)
            }
            "typing/prefer-self-return" => self_returns::check(context),
            "typing/untyped-dict-field" => untyped_fields::check(context),
            "typing/untyped-dict-return" => untyped_returns::check(context),
            "typing/duplicate-literal-type" => literal_types::check(context),
            "typing/literal-duplicates-enum" => literal_types::check_enum_duplicates(context),
            "visibility/prefer-private-symbol" => {
                let mut findings = members::check_internal_members(context);
                findings.extend(module_symbols::check(context));
                findings.extend(members::check_internal_attributes(context));
                findings.extend(members::check_test_only_functions(context));
                findings.extend(members::check_test_only_attributes(context));
                declared_public::undeclared(findings, context.contracts)
            }
            "visibility/foreign-private-access" => private_access::check(context),
            "api/deep-reexport" => deep_reexports::check(context),
            "api/foreign-reexport" => foreign_reexports::check(context),
            "layout/forbidden-docstring" => docstrings::check(context),
            _ => Vec::new(),
        };
        for finding in raised {
            let module = finding.source_module.as_deref().unwrap_or_default();
            if enabled(rule, module, &finding.path) {
                found.push(violation(rule, finding));
            }
        }
    }
    if matches!(
        rule.code.as_str(),
        "complexity/excess-positional-parameters" | "typing/untyped-dict-return"
    ) {
        protocols::keep_contract(context, &mut found);
    }
    Ok(found)
}

fn violation(rule: &CatalogRule, finding: StructureFinding) -> Violation {
    let line = finding.position.map(|(line, _)| line);
    Violation {
        code: rule.code.clone(),
        rule: rule.name.clone(),
        category: rule.category.clone(),
        message: finding.message,
        path: finding.path,
        line,
        column: finding
            .position
            .filter(|_| !finding.column_less)
            .map(|(_, column)| column),
        end_line: finding.end_line.or(line.filter(|_| !finding.column_less)),
        end_column: finding.end_column,
        source_module: finding.source_module,
        target_module: finding.target_module,
        import_chain: Vec::new(),
        feature: finding.feature,
        layer: finding.layer,
        edge: None,
        expected: finding.expected,
        hint: Some(finding.hint),
        fix: finding.fix,
    }
}

pub(super) fn last_segment(name: &str) -> &str {
    name.rsplit('.').next().unwrap_or(name)
}
