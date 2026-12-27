//! Names that a literal branch of a module `__getattr__` imports and returns.
//! Only a from-import of that name runs the branch, not importing the module.
use super::{ImportDetail, ParsedSource, SourceFile, is_type_checking};
use crate::checker::analysis::installed::static_all;
use crate::checker::analysis::ordering::bound_names;
use ruff_python_ast::{CmpOp, Expr, ModModule, Pattern, Stmt};
use ruff_text_size::Ranged;
use std::collections::{HashMap, HashSet};

pub(super) fn exports(
    source: &SourceFile,
    parsed: &ParsedSource,
    details: &[ImportDetail],
) -> HashMap<String, usize> {
    let mut exports = HashMap::new();
    let tree = parsed.module();
    let mut handlers = tree
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .filter(|f| f.name.as_str() == "__getattr__");
    let Some(handler) = handlers.next() else {
        return exports;
    };
    if handlers.next().is_some() || !handler.decorator_list.is_empty() || handler.is_async {
        return exports;
    }
    let Some(argument) = handler.parameters.iter_non_variadic_params().next() else {
        return exports;
    };
    let Some(mut public) = static_all(tree) else {
        return exports;
    };
    // A module binding takes precedence over `__getattr__`. An import that is only
    // there for type checkers does not bind the name at runtime.
    for stmt in &tree.body {
        match stmt {
            Stmt::If(node) if is_type_checking(&node.test) && node.elif_else_clauses.is_empty() => {
                continue;
            }
            Stmt::ImportFrom(node) if node.names.iter().any(|a| a.name.as_str() == "*") => {
                return exports;
            }
            // Any other block may bind a name on some path.
            Stmt::If(_)
            | Stmt::Try(_)
            | Stmt::With(_)
            | Stmt::For(_)
            | Stmt::While(_)
            | Stmt::Match(_) => return exports,
            _ => {}
        }
        for name in bound_names(stmt) {
            if name == "__getattr__" && stmt.start() > handler.start() {
                return exports;
            }
            public.remove(name);
        }
    }
    for (name, body) in branches(&handler.body, argument.parameter.name.as_str()) {
        if !public.remove(name) {
            continue;
        }
        let Some(import) = forwarding(body) else {
            continue;
        };
        let line = parsed.text.line_at(usize::from(import.start()));
        if let Some(position) = details
            .iter()
            .position(|edge| edge.line == line && !edge.type_checking)
        {
            exports.insert(format!("{}.{name}", source.module), position);
        }
    }
    exports
}

/// The complete set of literal names served by a simple lazy handler. Unlike
/// import tracking, facade suggestions cannot rely on a partial prefix.
pub(crate) fn handler_names(tree: &ModModule) -> Option<HashSet<&str>> {
    let handler = tree
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .find(|f| f.name.as_str() == "__getattr__")?;
    let params = &handler.parameters;
    if handler.is_async || !handler.decorator_list.is_empty() || params.len() != 1 {
        return None;
    }
    let argument = params
        .posonlyargs
        .iter()
        .chain(&params.args)
        .next()?
        .parameter
        .name
        .as_str();
    let [guards @ .., Stmt::Raise(fallback)] = handler.body.as_slice() else {
        return None;
    };
    let error = fallback.exc.as_deref()?.as_call_expr()?;
    if !matches!(&*error.func, Expr::Name(name) if name.id.as_str() == "AttributeError")
        || guards.is_empty()
        || !guards.iter().all(Stmt::is_if_stmt)
    {
        return None;
    }
    let cases = branches(guards, argument);
    if cases.len() != guards.len() || !cases.iter().all(|(_, body)| simple_case(body, argument)) {
        return None;
    }
    Some(cases.into_iter().map(|(name, _)| name).collect())
}

/// Only allow local setup, a cache write to globals()[argument] and a return.
fn simple_case(body: &[Stmt], argument: &str) -> bool {
    let [setup @ .., Stmt::Return(result)] = body else {
        return false;
    };
    result.value.as_deref().is_some_and(Expr::is_name_expr) && setup.iter().all(|statement| match statement {
        Stmt::ImportFrom(node) => node.names.iter().all(|alias|
            alias.asname.as_ref().unwrap_or(&alias.name).as_str() != argument),
        Stmt::Assign(node) => match node.targets.as_slice() {
            [Expr::Name(name)] => name.id.as_str() != argument
                && matches!(&*node.value, Expr::Call(call) if call.func.is_name_expr() && call.arguments.is_empty()),
            [Expr::Subscript(cache)] => node.value.is_name_expr()
                && matches!(&*cache.slice, Expr::Name(name) if name.id.as_str() == argument)
                && matches!(&*cache.value, Expr::Call(call) if call.arguments.is_empty()
                    && matches!(&*call.func, Expr::Name(name) if name.id.as_str() == "globals")),
            _ => false,
        },
        _ => false,
    })
}

fn branches<'a>(body: &'a [Stmt], argument: &str) -> Vec<(&'a str, &'a [Stmt])> {
    let mut branches = Vec::new();
    for stmt in body {
        match stmt {
            Stmt::If(branch) if branch.elif_else_clauses.is_empty() => {
                let Expr::Compare(test) = branch.test.as_ref() else {
                    break;
                };
                let ([CmpOp::Eq], [Expr::Name(left), Expr::StringLiteral(name)]) =
                    (&*test.ops, &*test.operands)
                else {
                    break;
                };
                if left.id.as_str() != argument {
                    break;
                }
                branches.push((name.value.to_str(), branch.body.as_slice()));
            }
            Stmt::Match(node) if matches!(node.subject.as_ref(), Expr::Name(name) if name.id.as_str() == argument) =>
            {
                for case in &node.cases {
                    let Pattern::MatchValue(value) = &case.pattern else {
                        break;
                    };
                    let Expr::StringLiteral(name) = value.value.as_ref() else {
                        break;
                    };
                    if case.guard.is_some() {
                        break;
                    }
                    branches.push((name.value.to_str(), case.body.as_slice()));
                }
                break;
            }
            _ => break,
        }
    }
    branches
}

fn forwarding(body: &[Stmt]) -> Option<&Stmt> {
    let [import @ Stmt::ImportFrom(node), Stmt::Return(result)] = body else {
        return None;
    };
    let [alias] = node.names.as_slice() else {
        return None;
    };
    let returned = result.value.as_deref()?.as_name_expr()?;
    (returned.id.as_str() == alias.asname.as_ref().unwrap_or(&alias.name).as_str())
        .then_some(import)
}
