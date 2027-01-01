//! Versioned data supplied by a project. No plugin imports or executable hooks.
use super::plan::{Origin, Plan, Query, Scope};
use super::sdk::Sdk;
use crate::checker::files::is_identifier;
use crate::checker::settings::RuleDomain;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::sync::Arc;

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Manifest {
    format: u32,
    namespace: String,
    /// Format 2 states it. Format 1 leaves it to each selector.
    #[serde(default)]
    domain: Option<RuleDomain>,
    #[serde(default)]
    handlers: Option<Handlers>,
    #[serde(default)]
    annotation_wrappers: Vec<String>,
    #[serde(default)]
    wiring_bases: Vec<String>,
    rules: Vec<Declaration>,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Handlers {
    pub constructors: Vec<String>,
    pub methods: Vec<String>,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Declaration {
    pub name: String,
    pub imports: Vec<String>,
    pub doc: Documentation,
    pub selector: Selector,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Documentation {
    pub summary: String,
    pub canonical: String,
    pub fix: String,
    #[serde(default)]
    rationale: String,
    #[serde(default)]
    bad: String,
    #[serde(default)]
    good: String,
    #[serde(default)]
    smell: String,
    #[serde(default)]
    no_smell: String,
    #[serde(default)]
    repair: String,
    #[serde(default)]
    subject: String,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Keyword {
    pub name: String,
    pub hint: String,
    #[serde(default)]
    pub allow_none: bool,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "kebab-case", deny_unknown_fields)]
pub enum Selector {
    Project {
        verb: String,
        subject: String,
        steps: Vec<(String, Vec<String>)>,
    },
    InstanceName {
        constructors: Vec<String>,
        name: String,
        #[serde(default)]
        decorates: bool,
        #[serde(default)]
        prefix_only: bool,
        #[serde(default)]
        hint: Option<String>,
    },
    DecoratorKeywords {
        constructors: Vec<String>,
        methods: Vec<String>,
        enabled_by: String,
        required: Vec<Keyword>,
    },
    RedundantResponse(Box<Response>),
    SeparateDeclarations(Separation),
    ForwardingFactory(Factory),
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Response {
    pub constructors: Vec<String>,
    pub methods: Vec<String>,
    pub responses: Vec<String>,
    pub contracts: Vec<String>,
    pub status: u16,
    pub constants: Vec<String>,
    pub replacement: String,
    pub handler: String,
    pub keywords: ResponseKeywords,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ResponseKeywords {
    pub skip_constructor: Vec<String>,
    pub skip_decorator: Vec<String>,
    pub model: String,
    pub status: String,
    pub contract: String,
    pub contract_status: String,
    pub contract_metadata: Vec<String>,
}

impl ResponseKeywords {
    fn valid(&self) -> bool {
        self.skip_constructor
            .iter()
            .chain(&self.skip_decorator)
            .chain(&self.contract_metadata)
            .chain([
                &self.model,
                &self.status,
                &self.contract,
                &self.contract_status,
            ])
            .all(|name| is_identifier(name))
    }
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Separation {
    pub constructors: Vec<String>,
    pub description: String,
    pub bases: Vec<String>,
    pub class_kind: String,
    pub class_file: String,
    pub factories: Vec<String>,
    pub value_kind: String,
    pub value_file: String,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Factory {
    pub base: String,
    pub decorator: String,
    pub options: Vec<String>,
    pub result_keyword: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PackedRule {
    pub doc: Documentation,
    pub imports: Vec<String>,
    pub handlers: Option<Handlers>,
    pub annotation_wrappers: Vec<String>,
}

impl Selector {
    pub fn structure(&self) -> bool {
        matches!(
            self,
            Self::SeparateDeclarations(_) | Self::ForwardingFactory(_)
        )
    }

    fn valid(&self) -> bool {
        match self {
            Self::Project { .. } => true,
            Self::InstanceName {
                constructors,
                name,
                hint,
                ..
            } => {
                qualified(constructors)
                    && is_identifier(name)
                    && hint.as_ref().is_none_or(|value| !value.trim().is_empty())
            }
            Self::DecoratorKeywords {
                constructors,
                methods,
                enabled_by,
                required,
            } => {
                qualified(constructors)
                    && identifiers(methods)
                    && is_identifier(enabled_by)
                    && !required.is_empty()
                    && required
                        .iter()
                        .all(|key| is_identifier(&key.name) && !key.hint.trim().is_empty())
            }
            Self::RedundantResponse(r) => {
                qualified(&r.constructors)
                    && identifiers(&r.methods)
                    && qualified(&r.responses)
                    && qualified(&r.contracts)
                    && qualified(&r.constants)
                    && (100..=599).contains(&r.status)
                    && r.keywords.valid()
                    && !r.handler.trim().is_empty()
                    && !r.replacement.trim().is_empty()
            }
            Self::SeparateDeclarations(r) => {
                qualified(&r.constructors)
                    && qualified(&r.bases)
                    && qualified(&r.factories)
                    && !r.class_file.trim().is_empty()
                    && !r.value_file.trim().is_empty()
            }
            Self::ForwardingFactory(r) => {
                dotted(&r.base)
                    && dotted(&r.decorator)
                    && identifiers(&r.options)
                    && r.options.contains(&r.result_keyword)
            }
        }
    }
}

fn dotted(name: &str) -> bool {
    name.contains('.') && name.split('.').all(is_identifier)
}
fn qualified(values: &[String]) -> bool {
    !values.is_empty() && values.iter().all(|v| dotted(v))
}
fn identifiers(values: &[String]) -> bool {
    !values.is_empty() && values.iter().all(|v| is_identifier(v))
}

pub(crate) fn valid_part(value: &str) -> bool {
    value.starts_with(|c: char| c.is_ascii_lowercase())
        && value.split('-').all(|part| {
            !part.is_empty()
                && part
                    .bytes()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
        })
}

pub fn compile(
    path: &str,
    text: &str,
    plans: &mut Vec<Plan>,
    codes: &mut HashSet<String>,
) -> Result<(), String> {
    let pack: Manifest = serde_json::from_str(text).map_err(|error| error.to_string())?;
    match (pack.format, pack.domain) {
        (1, None) | (2, Some(_)) => {}
        (1, Some(_)) => return Err("rule pack format 1 has no domain".into()),
        (2, None) => return Err("rule pack format 2 needs a domain".into()),
        (format, _) => {
            return Err(format!(
                "unsupported rule pack format {format} (expected 1 or 2)"
            ));
        }
    }
    let sdk = Sdk::of(pack.domain);
    let namespace = &pack.namespace;
    if !valid_part(namespace) || namespace == "project" || namespace == "all" {
        return Err(format!("invalid or reserved namespace {namespace}"));
    }
    if crate::checker::rules::builtin_family(namespace) {
        return Err(format!(
            "the {namespace} rules are built in; remove this pack from extensions"
        ));
    }
    if pack.rules.is_empty()
        || pack
            .handlers
            .as_ref()
            .is_some_and(|h| !qualified(&h.constructors) || !identifiers(&h.methods))
        || !pack
            .annotation_wrappers
            .iter()
            .chain(&pack.wiring_bases)
            .all(|s| dotted(s))
    {
        return Err("expected rules and valid qualified names in the pack".into());
    }
    if path.starts_with(".smelt/extensions/")
        && path.rsplit('/').next() != Some(format!("{namespace}.json").as_str())
    {
        return Err(format!(
            "expected {namespace}.json for namespace {namespace}"
        ));
    }
    let mut handlers = pack.handlers;
    let mut wrappers = pack.annotation_wrappers;
    for declaration in pack.rules {
        let code = format!("{namespace}/{}", declaration.name);
        if !valid_part(&declaration.name)
            || !identifiers(&declaration.imports)
            || !declaration.selector.valid()
            || [
                &declaration.doc.summary,
                &declaration.doc.canonical,
                &declaration.doc.fix,
            ]
            .iter()
            .any(|s| s.trim().is_empty())
        {
            return Err(format!("invalid rule declaration {code}"));
        }
        if !codes.insert(code.clone()) {
            return Err(format!("duplicate rule {code}"));
        }
        let (query, scope) = match declaration.selector {
            Selector::Project {
                verb,
                subject,
                steps,
            } => {
                let steps = steps
                    .iter()
                    .map(|(method, args)| {
                        (method.as_str(), args.iter().map(String::as_str).collect())
                    })
                    .collect();
                super::python::lower_steps(sdk, &verb, &subject, &steps)
                    .map_err(|error| format!("{code}: {error}"))?
            }
            selector => (Query::Packed(Arc::new(selector)), Scope::default()),
        };
        plans.push(Plan {
            code,
            origin: Origin {
                path: path.into(),
                line: 1,
                column: 1,
            },
            domain: sdk.domain.unwrap_or_else(|| query.domain()),
            hint: declaration.doc.canonical.clone(),
            scope,
            query,
            pack: Some(Arc::new(PackedRule {
                doc: declaration.doc,
                imports: declaration.imports,
                handlers: handlers.take(),
                annotation_wrappers: std::mem::take(&mut wrappers),
            })),
        });
    }
    Ok(())
}
