//! frameworks/fastapi-canon-contract-in-router and frameworks/fastapi-canon-contract-in-router: separate FastAPI Canon routers from wire models and errors.
use super::{StructureContext, StructureFinding, naming};
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, direct_import_bindings, qualified_name,
};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Expr, ExprCall, Stmt, StmtClassDef};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;
use std::collections::{HashMap, HashSet};

const ROUTERS: [&str; 2] = [
    "fastapi_canon.APIRouter",
    "fastapi_canon.routing.api_router.APIRouter",
];
const ERRORS: [&str; 2] = ["fastapi_canon.Error", "fastapi_canon.error.Error"];
const MODEL_BASES: [&str; 4] = [
    "pydantic.BaseModel",
    "pydantic.main.BaseModel",
    "pydantic.v1.BaseModel",
    "pydantic.v1.main.BaseModel",
];

pub fn check_models(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let mut routers = router_modules(context).peekable();
    if routers.peek().is_none() {
        return Vec::new();
    }
    let models = ModelAncestry {
        sources: context
            .sources
            .iter()
            .map(|&(source, parsed)| (source.module.as_str(), (source, parsed)))
            .collect(),
    };
    let mut found = Vec::new();
    for (source, parsed, scope) in routers {
        for statement in &parsed.module().body {
            if let Stmt::ClassDef(class) = statement
                && models.derives_from_pydantic(class, source, &scope)
            {
                let name = class.name.as_str();
                found.push(finding(
                    context,
                    (source, parsed),
                    parsed.class_start(class),
                    name,
                    "wire model",
                    "schemas.py",
                ));
            }
        }
    }
    found
}

pub fn check_errors(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let mut found = Vec::new();
    for (source, parsed, scope) in router_modules(context) {
        for statement in &parsed.module().body {
            if let Some((name, call)) = assigned_call(statement)
                && matches_constructor(call, &scope.imports, &ERRORS)
            {
                found.push(finding(
                    context,
                    (source, parsed),
                    statement.start(),
                    name,
                    "HTTP error",
                    "errors.py",
                ));
            }
        }
    }
    found
}

fn router_modules<'a>(
    context: &StructureContext<'a>,
) -> impl Iterator<Item = (&'a SourceFile, &'a ParsedSource, Scope<'a>)> {
    context.sources.iter().filter_map(|&(source, parsed)| {
        if !parsed.text.text.contains("fastapi_canon") {
            return None;
        }
        let scope = Scope::new(source, parsed)?;
        parsed
            .module()
            .body
            .iter()
            .filter_map(assigned_call)
            .any(|(_, call)| matches_constructor(call, &scope.imports, &ROUTERS))
            .then_some((source, parsed, scope))
    })
}

fn matches_constructor(call: &ExprCall, imports: &Names<'_>, names: &[&str]) -> bool {
    qualified_name(&call.func, imports).is_some_and(|name| names.contains(&name.as_str()))
}

fn assigned_call(statement: &Stmt) -> Option<(&str, &ExprCall)> {
    let (target, value) = match statement {
        Stmt::Assign(assignment) => {
            let [target] = assignment.targets.as_slice() else {
                return None;
            };
            (target, assignment.value.as_ref())
        }
        Stmt::AnnAssign(assignment) => (assignment.target.as_ref(), assignment.value.as_deref()?),
        _ => return None,
    };
    match (target, value) {
        (Expr::Name(target), Expr::Call(call)) => Some((target.id.as_str(), call)),
        _ => None,
    }
}

struct Scope<'a> {
    imports: Names<'a>,
    counts: BindingCounts<'a>,
}

impl<'a> Scope<'a> {
    fn new(source: &SourceFile, parsed: &'a ParsedSource) -> Option<Self> {
        let module = parsed.module();
        let counts = BindingCounts::new(module, Coverage::Full);
        if counts.get("*") > 0 {
            return None;
        }
        let mut imports = direct_import_bindings(module, &source.module, source.is_package);
        imports.retain(|name, _| counts.get(name) == 1);
        Some(Self { imports, counts })
    }

    fn bases(&self, class: &StmtClassDef, module: &str) -> Vec<String> {
        class
            .bases()
            .iter()
            .filter_map(|base| {
                let base = match base {
                    Expr::Subscript(node) => node.value.as_ref(),
                    other => other,
                };
                qualified_name(base, &self.imports).or_else(|| match base {
                    Expr::Name(name) if self.counts.get(name.id.as_str()) == 1 => {
                        Some(format!("{module}.{}", name.id))
                    }
                    _ => None,
                })
            })
            .collect()
    }
}

struct ModelAncestry<'a> {
    sources: HashMap<&'a str, (&'a SourceFile, &'a ParsedSource)>,
}

impl ModelAncestry<'_> {
    fn derives_from_pydantic(
        &self,
        class: &StmtClassDef,
        source: &SourceFile,
        scope: &Scope<'_>,
    ) -> bool {
        let mut pending = scope.bases(class, &source.module);
        let mut seen = HashSet::new();
        while let Some(base) = pending.pop() {
            if MODEL_BASES.contains(&base.as_str()) {
                return true;
            }
            if seen.insert(base.clone())
                && let Some((module, symbol)) = base.rsplit_once('.')
            {
                pending.extend(self.project_bases(module, symbol).unwrap_or_default());
            }
        }
        false
    }

    fn project_bases(&self, module: &str, symbol: &str) -> Option<Vec<String>> {
        let &(source, parsed) = self.sources.get(module)?;
        let scope = Scope::new(source, parsed)?;
        if scope.counts.get(symbol) != 1 {
            return None;
        }
        if let Some(import) = scope.imports.get(symbol) {
            return Some(vec![import.clone()]);
        }
        let class = parsed.module().body.iter().find_map(|stmt| match stmt {
            Stmt::ClassDef(class) if class.name.as_str() == symbol => Some(class),
            _ => None,
        })?;
        Some(scope.bases(class, module))
    }
}

fn finding(
    context: &StructureContext<'_>,
    (source, parsed): (&SourceFile, &ParsedSource),
    offset: TextSize,
    name: &str,
    kind: &str,
    file: &str,
) -> StructureFinding {
    let (line, column) = parsed.text.position(usize::from(offset));
    StructureFinding {
        message: format!("{kind} {name} is defined in a FastAPI Canon router module"),
        position: Some((line, column + 1)),
        expected: json!({"name": name, "module": file}),
        hint: format!("Define {name} in {file} and import it into the router."),
        ..naming::named(context, &source.module, source.path.clone())
    }
}
