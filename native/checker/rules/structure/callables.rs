//! A direct call can preserve an operation already spelled out by the class.
use super::{StructureContext, StructureFinding, protocols};
use crate::checker::analysis::bindings::BindingCounts;
use crate::checker::analysis::hierarchy::Hierarchy;
use crate::checker::project_rules::Words;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef};
use serde_json::json;

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let hierarchy = Hierarchy::new(context.sources, definitions);
    let contracts = protocols::single_method_contracts(context);
    let mut found = Vec::new();
    for (module, (file, parsed)) in context.sources.iter().enumerate() {
        for class in parsed
            .module()
            .body
            .iter()
            .filter_map(Stmt::as_class_def_stmt)
        {
            let Some(method) = sole_method(class) else {
                continue;
            };
            let owner = class.name.as_str();
            let name = method.name.as_str();
            let Some(reason) = redundancy(owner, name) else {
                continue;
            };
            if !hierarchy
                .descendants(&format!("{}.{owner}", file.module))
                .is_empty()
                || contracts.get(name).is_some_and(|required| {
                    required.iter().any(|&contract| {
                        protocols::implements(definitions, contract, (module, method))
                    })
                })
            {
                continue;
            }
            let (line, column) = parsed
                .text
                .position(usize::from(parsed.function_start(method)));
            found.push(StructureFinding {
                message: format!("{owner}.{name} {reason}"),
                path: file.path.clone(),
                source_module: Some(file.module.clone()),
                position: Some((line, column + 1)),
                expected: json!({"class": owner, "method": name, "reason": reason}),
                hint: "Check callers and interface contracts before replacing this method with __call__ and calling the instance directly.".into(),
                ..StructureFinding::default()
            });
        }
    }
    found
}

fn sole_method(class: &StmtClassDef) -> Option<&StmtFunctionDef> {
    if !class.bases().is_empty() || !class.keywords().is_empty() || !class.decorator_list.is_empty()
    {
        return None;
    }
    let mut methods = class
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .filter(|method| !method.name.starts_with('_'));
    let method = methods.next()?;
    if methods.next().is_some() || !method.decorator_list.is_empty() {
        return None;
    }
    let params = &method.parameters;
    let receiver = params.posonlyargs.iter().chain(&params.args).next()?;
    let bindings = BindingCounts::class_namespace(class);
    if receiver.parameter.name.as_str() != "self"
        || bindings.get("__call__") != 0
        || bindings.get(method.name.as_str()) != 1
        || bindings
            .names()
            .any(|name| !name.starts_with('_') && name != method.name.as_str())
    {
        return None;
    }
    let mut loops = UnconditionalLoop(false);
    loops.visit_body(&method.body);
    (!loops.0).then_some(method)
}

struct UnconditionalLoop(bool);

impl<'a> Visitor<'a> for UnconditionalLoop {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        match stmt {
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => {}
            Stmt::While(node) if matches!(&*node.test, Expr::BooleanLiteral(value) if value.value) => {
                self.0 = true
            }
            _ if !self.0 => visitor::walk_stmt(self, stmt),
            _ => {}
        }
    }

    fn visit_expr(&mut self, _: &'a Expr) {}
}

fn redundancy(owner: &str, name: &str) -> Option<&'static str> {
    let mut class = Words::default();
    let mut method = Words::default();
    let words: Vec<_> = class.split(owner).iter().collect();
    let parts: Vec<_> = method.split(name).iter().collect();
    let (&verb, arguments) = parts.split_first()?;
    let (&first, rest) = words.split_first()?;
    const OPERATIONS: &[&str] = &[
        "activate",
        "create",
        "deactivate",
        "delete",
        "export",
        "format",
        "import",
        "parse",
        "present",
        "send",
        "update",
        "validate",
    ];
    if !rest.is_empty() && OPERATIONS.contains(&first) {
        if matches!(name, "execute" | "run" | "handle") {
            return Some("adds only a generic verb to the operation named by the class");
        }
        if words == parts {
            return Some("repeats the operation named by the class");
        }
    }
    let (role, object) = words.split_last()?;
    let operation = match *role {
        "formatter" => "format",
        "parser" => "parse",
        "presenter" => "present",
        "sender" => "send",
        "validator" => "validate",
        _ => return None,
    };
    (verb == operation && (arguments.is_empty() || arguments == object))
        .then_some("repeats the operation named by the class")
}
