//! Names that a literal branch of a module `__getattr__` imports and returns.
//! Only a from-import of that name runs the branch, not importing the module.
use super::{ImportDetail, ParsedSource, SourceFile, is_type_checking};
use crate::checker::analysis::installed::{definition_names, static_all};
use ruff_python_ast::{CmpOp, Expr, Pattern, Stmt};
use ruff_text_size::Ranged;
use std::collections::HashMap;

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
    let bound = definition_names(tree);
    public.retain(|name| !bound.contains(name.as_str()));
    for stmt in &tree.body {
        let aliases = match stmt {
            Stmt::Import(node) => &node.names,
            Stmt::ImportFrom(node) => &node.names,
            Stmt::If(node) if is_type_checking(&node.test) && node.elif_else_clauses.is_empty() => {
                continue;
            }
            Stmt::Assign(node) if node.targets.iter().any(replaces_handler) => return exports,
            // Any other block may bind a name on some path.
            Stmt::If(_)
            | Stmt::Try(_)
            | Stmt::With(_)
            | Stmt::For(_)
            | Stmt::While(_)
            | Stmt::Match(_) => return exports,
            _ => continue,
        };
        for alias in aliases {
            if alias.name.as_str() == "*" {
                return exports;
            }
            public.remove(alias.asname.as_ref().unwrap_or(&alias.name).as_str());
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

fn replaces_handler(target: &Expr) -> bool {
    matches!(target, Expr::Name(name) if name.id.as_str() == "__getattr__")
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
