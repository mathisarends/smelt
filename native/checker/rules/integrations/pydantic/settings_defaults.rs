//! pydantic/forbidden-settings-default: environment-backed settings fields that declare a fallback value.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, dotted_tail, import_bindings, qualified_name,
};
use crate::checker::analysis::namespace::{Namespace, project_namespaces, resolve_dotted};
use crate::checker::files::SourceFile;
use crate::checker::rules::structure::{StructureContext, StructureFinding};
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::{Arguments, Expr, Stmt, StmtAnnAssign, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::{HashMap, HashSet};

const SETTINGS: [&str; 3] = [
    "pydantic_settings.BaseSettings",
    "pydantic.BaseSettings",
    "pydantic.v1.BaseSettings",
];
const FIELDS: [&str; 2] = ["pydantic.Field", "pydantic.v1.Field"];
const BUILTIN_TYPES: [&str; 9] = [
    "bool",
    "bytes",
    "dict",
    "float",
    "frozenset",
    "int",
    "list",
    "set",
    "str",
];
const CLASS_VARS: [&str; 2] = ["typing.ClassVar", "typing_extensions.ClassVar"];

/// A uniquely bound, undecorated top-level class.
struct Candidate<'a> {
    node: &'a StmtClassDef,
    name: String,
    bases: Vec<String>,
}

struct ModuleClasses<'a> {
    source: &'a SourceFile,
    parsed: &'a ParsedSource,
    bindings: Names<'a>,
    candidates: Vec<Candidate<'a>>,
}

pub(in crate::checker::rules) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let namespaces = namespaces(context);
    let modules: Vec<ModuleClasses<'_>> = context
        .sources
        .par_iter()
        .filter_map(|(source, parsed)| module_classes(source, parsed, &namespaces))
        .collect();
    let settings = settings_classes(&modules);
    let mut found = Vec::new();
    for module in &modules {
        for candidate in &module.candidates {
            if !settings.contains(candidate.name.as_str()) {
                continue;
            }
            for statement in &candidate.node.body {
                let Stmt::AnnAssign(node) = statement else {
                    continue;
                };
                if let Some(kind) = default_kind(node, &module.bindings) {
                    found.push(finding(module, candidate, node, kind));
                }
            }
        }
    }
    found
}

/// The project's namespaces and the libraries that define `BaseSettings`, so that a
/// project module re-exporting it resolves to its library name.
fn namespaces<'a>(context: &StructureContext<'a>) -> HashMap<&'a str, Namespace> {
    let mut namespaces = project_namespaces(context.sources, &context.files.packages);
    for library in ["pydantic_settings", "pydantic", "pydantic.v1"] {
        namespaces.entry(library).or_insert_with(|| Namespace {
            imported: HashMap::new(),
            defined: HashSet::from(["BaseSettings".to_owned()]),
        });
    }
    namespaces
}

fn module_classes<'a>(
    source: &'a SourceFile,
    parsed: &'a ParsedSource,
    namespaces: &HashMap<&str, Namespace>,
) -> Option<ModuleClasses<'a>> {
    let tree = parsed.module();
    if !tree.body.iter().any(Stmt::is_class_def_stmt) {
        return None;
    }
    let bound = BindingCounts::new(tree, Coverage::Full);
    if bound.get("*") > 0 {
        return None;
    }
    // A name bound twice, even in another scope, is unknown.
    let bindings: Names<'a> = import_bindings(tree, &source.module, source.is_package)
        .into_iter()
        .filter(|(name, _)| bound.get(name) == 1)
        .collect();
    let candidates: Vec<Candidate<'a>> = tree
        .body
        .iter()
        .filter_map(Stmt::as_class_def_stmt)
        .filter(|class| bound.get(class.name.as_str()) == 1 && class.decorator_list.is_empty())
        .map(|class| Candidate {
            node: class,
            name: format!("{}.{}", source.module, class.name),
            bases: class
                .bases()
                .iter()
                .filter_map(|base| resolve_base(base, &source.module, &bindings, namespaces))
                .collect(),
        })
        .filter(|candidate| !candidate.bases.is_empty())
        .collect();
    (!candidates.is_empty()).then_some(ModuleClasses {
        source,
        parsed,
        bindings,
        candidates,
    })
}

fn resolve_base(
    base: &Expr,
    module: &str,
    bindings: &Names<'_>,
    namespaces: &HashMap<&str, Namespace>,
) -> Option<String> {
    let qualified = match base {
        Expr::Name(name) if !bindings.contains_key(name.id.as_str()) => {
            format!("{module}.{}", name.id)
        }
        other => qualified_name(other, bindings)?,
    };
    match resolve_dotted(&qualified, namespaces)? {
        (owner, Some(name)) => Some(format!("{owner}.{name}")),
        (_, None) => None,
    }
}

/// The classes that reach `BaseSettings` through recognized classes.
fn settings_classes<'a>(modules: &'a [ModuleClasses<'a>]) -> HashSet<&'a str> {
    let mut settings: HashSet<&str> = SETTINGS.into_iter().collect();
    loop {
        let before = settings.len();
        for candidate in modules.iter().flat_map(|module| &module.candidates) {
            if candidate
                .bases
                .iter()
                .any(|base| settings.contains(base.as_str()))
            {
                settings.insert(&candidate.name);
            }
        }
        if settings.len() == before {
            return settings;
        }
    }
}

/// How a field declares its fallback, or `None` for a required or unknown field.
fn default_kind(node: &StmtAnnAssign, bindings: &Names<'_>) -> Option<&'static str> {
    let name = node.target.as_name_expr()?.id.as_str();
    let value = node.value.as_deref()?;
    // `model_config` configures the class; underscored names are private attributes.
    if name == "model_config" || name.starts_with('_') || is_class_var(&node.annotation, bindings) {
        return None;
    }
    match value {
        Expr::EllipsisLiteral(_) => None,
        Expr::Call(call) => match qualified_name(&call.func, bindings) {
            Some(callee) if FIELDS.contains(&callee.as_str()) => field_default(&call.arguments),
            // Another call can be a field wrapper without a default; a constructed
            // object cannot.
            _ => constructs_value(&call.func).then_some("value"),
        },
        _ => Some("value"),
    }
}

fn constructs_value(callee: &Expr) -> bool {
    let name = dotted_tail(callee);
    BUILTIN_TYPES.contains(&name.as_str())
        || (name.starts_with(char::is_uppercase)
            && !name.ends_with("Field")
            && !name.ends_with("PrivateAttr"))
}

fn field_default(arguments: &Arguments) -> Option<&'static str> {
    // Unpacked arguments can hold a default this check cannot see.
    if arguments.args.iter().any(Expr::is_starred_expr) {
        return None;
    }
    if let Some(default) = arguments.args.first() {
        return (!default.is_ellipsis_literal_expr()).then_some("value");
    }
    arguments.keywords.iter().find_map(|keyword| {
        match keyword
            .arg
            .as_ref()
            .map(ruff_python_ast::Identifier::as_str)
        {
            Some("default") if !keyword.value.is_ellipsis_literal_expr() => Some("value"),
            Some("default_factory") => Some("factory"),
            _ => None,
        }
    })
}

fn is_class_var(annotation: &Expr, bindings: &Names<'_>) -> bool {
    match annotation {
        Expr::Subscript(item) => is_class_var(&item.value, bindings),
        // A quoted annotation is only read for this one marker.
        Expr::StringLiteral(text) => text.value.to_str().contains("ClassVar"),
        other => {
            qualified_name(other, bindings).is_some_and(|name| CLASS_VARS.contains(&name.as_str()))
        }
    }
}

fn finding(
    module: &ModuleClasses<'_>,
    candidate: &Candidate<'_>,
    node: &StmtAnnAssign,
    kind: &str,
) -> StructureFinding {
    let text = &module.parsed.text;
    let (line, column) = text.position(usize::from(node.start()));
    let (end_line, end_column) = text.position(usize::from(node.end()));
    let field = node
        .target
        .as_name_expr()
        .map_or("", |name| name.id.as_str());
    let class = candidate.node.name.as_str();
    StructureFinding {
        message: format!("settings field {class}.{field} declares a default"),
        path: module.source.path.clone(),
        position: Some((line, column + 1)),
        end_line: Some(end_line),
        end_column: Some(end_column + 1),
        source_module: Some(module.source.module.clone()),
        // The default itself is left out: it can hold a credential.
        expected: json!({
            "class": class,
            "field": field,
            "default": kind,
            "automatic_rewrite": false,
        }),
        hint: "Remove the default and set the value explicitly in each deployment and test \
               environment."
            .to_owned(),
        ..StructureFinding::default()
    }
}
