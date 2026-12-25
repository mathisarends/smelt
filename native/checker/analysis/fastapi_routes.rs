//! Resolve HTTP decorators against router instances assigned once at module scope.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, direct_import_bindings, qualified_name,
};
use crate::checker::analysis::nodes::assigned_call;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Arguments, Decorator, Expr};
use ruff_text_size::{Ranged, TextSize};
use std::collections::HashSet;

pub const APPLICATIONS: [&str; 2] = ["fastapi.FastAPI", "fastapi.applications.FastAPI"];

pub const FASTAPI_ROUTERS: [&str; 2] = ["fastapi.APIRouter", "fastapi.routing.APIRouter"];
/// fastapi-canon 0.42 renamed its `APIRouter` to `Router`.
pub const CANON_ROUTERS: [&str; 4] = [
    "fastapi_canon.Router",
    "fastapi_canon.routing.api_router.Router",
    "fastapi_canon.APIRouter",
    "fastapi_canon.routing.api_router.APIRouter",
];
const METHODS: [&str; 9] = [
    "api_route",
    "delete",
    "get",
    "head",
    "options",
    "patch",
    "post",
    "put",
    "trace",
];

pub struct Routes<'a> {
    pub imports: Names<'a>,
    routers: HashSet<&'a str>,
}

impl<'a> Routes<'a> {
    pub fn resolve(
        source: &SourceFile,
        parsed: &'a ParsedSource,
        coverage: Coverage,
        accepts: impl Fn(&str, &Arguments) -> bool,
    ) -> Option<Self> {
        let module = parsed.module();
        let counts = BindingCounts::new(module, coverage);
        if counts.get("*") > 0 {
            return None;
        }
        let mut imports = direct_import_bindings(module, &source.module, source.is_package);
        imports.retain(|name, _| counts.get(name) == 1);
        let routers: HashSet<_> = module
            .body
            .iter()
            .filter_map(assigned_call)
            .filter(|(name, call)| {
                counts.get(name) == 1
                    && qualified_name(&call.func, &imports)
                        .is_some_and(|constructor| accepts(&constructor, &call.arguments))
            })
            .map(|(name, _)| name)
            .collect();
        (!routers.is_empty()).then_some(Self { imports, routers })
    }

    pub fn arguments<'d>(&self, decorator: &'d Decorator) -> Option<&'d Arguments> {
        let Expr::Call(call) = &decorator.expression else {
            return None;
        };
        let Expr::Attribute(method) = call.func.as_ref() else {
            return None;
        };
        let Expr::Name(owner) = method.value.as_ref() else {
            return None;
        };
        (METHODS.contains(&method.attr.as_str()) && self.routers.contains(owner.id.as_str()))
            .then_some(&call.arguments)
    }
}

/// HTTP handlers whose parameters are supplied by the router at dispatch.
pub fn handlers(source: &SourceFile, parsed: &ParsedSource) -> HashSet<TextSize> {
    if !parsed.text.text.contains("fastapi") {
        return HashSet::new();
    }
    let Some(routes) = Routes::resolve(source, parsed, Coverage::Direct, |constructor, _| {
        FASTAPI_ROUTERS.contains(&constructor)
            || CANON_ROUTERS.contains(&constructor)
            || APPLICATIONS.contains(&constructor)
    }) else {
        return HashSet::new();
    };
    parsed
        .module()
        .body
        .iter()
        .filter_map(ruff_python_ast::Stmt::as_function_def_stmt)
        .filter(|func| {
            func.decorator_list
                .iter()
                .any(|d| routes.arguments(d).is_some())
        })
        .map(Ranged::start)
        .collect()
}
