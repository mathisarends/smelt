//! Resolve HTTP decorators against router instances assigned once at module scope.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, direct_import_bindings, qualified_name,
};
use crate::checker::analysis::nodes::assigned_call;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Arguments, Decorator, Expr, Stmt};
use ruff_text_size::{Ranged, TextSize};
use std::collections::HashSet;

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

    pub fn arguments<'d>(
        &self,
        decorator: &'d Decorator,
        methods: &[String],
    ) -> Option<&'d Arguments> {
        let Expr::Call(call) = &decorator.expression else {
            return None;
        };
        let Expr::Attribute(method) = call.func.as_ref() else {
            return None;
        };
        let Expr::Name(owner) = method.value.as_ref() else {
            return None;
        };
        (methods.iter().any(|m| m == method.attr.as_str())
            && self.routers.contains(owner.id.as_str()))
        .then_some(&call.arguments)
    }
}

/// HTTP handlers whose parameters are supplied by the router at dispatch.
pub fn handlers(
    source: &SourceFile,
    parsed: &ParsedSource,
    plans: &[crate::checker::project_rules::Plan],
) -> HashSet<TextSize> {
    let mut found = HashSet::new();
    for plan in plans {
        let crate::checker::project_rules::Query::Packed(rule) = &plan.query else {
            continue;
        };
        let Some(handlers) = &rule.handlers else {
            continue;
        };
        if !handlers
            .constructors
            .iter()
            .any(|c| parsed.text.text.contains(c.split('.').next().unwrap()))
        {
            continue;
        }
        let Some(routes) = Routes::resolve(source, parsed, Coverage::Direct, |constructor, _| {
            handlers.constructors.iter().any(|item| item == constructor)
        }) else {
            continue;
        };
        found.extend(
            parsed
                .module()
                .body
                .iter()
                .filter_map(Stmt::as_function_def_stmt)
                .filter(|func| {
                    func.decorator_list
                        .iter()
                        .any(|d| routes.arguments(d, &handlers.methods).is_some())
                })
                .map(Ranged::start),
        );
    }
    found
}
