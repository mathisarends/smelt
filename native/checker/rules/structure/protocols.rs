//! Keep a signature finding at its project Protocol. Only collapse findings
//! that were actually emitted under the same rule and the applicable policies.
use super::StructureContext;
use crate::checker::analysis::definitions::Definitions;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::comparable::ComparableExpr;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::Ranged;
use std::collections::{HashMap, HashSet};

const PROTOCOLS: [&str; 2] = ["typing.Protocol", "typing_extensions.Protocol"];

pub(super) fn keep_contract(context: &StructureContext<'_>, found: &mut Vec<Violation>) {
    if found.len() < 2 {
        return;
    }
    let returns = found[0].code == "typing/untyped-dict-return";
    let reported: HashMap<_, _> = found
        .iter()
        .enumerate()
        .filter_map(|(i, v)| Some(((v.path.as_str(), v.line?), i)))
        .collect();
    let mut contracts = HashMap::<&str, Vec<(usize, &StmtClassDef)>>::new();
    let mut candidates = Vec::new();
    for (module, (file, parsed)) in context.sources.iter().enumerate() {
        for stmt in &parsed.module().body {
            let Stmt::ClassDef(class) = stmt else {
                continue;
            };
            let protocol = class
                .bases()
                .iter()
                .any(|base| context.definitions().is_one_of(module, base, &PROTOCOLS));
            // Inherited protocols and data attributes need more than a method comparison.
            if protocol
                && (class.bases().len() != 1
                    || class.body.iter().any(|stmt| {
                        !matches!(stmt, Stmt::FunctionDef(_) | Stmt::Pass(_) | Stmt::Expr(_))
                    }))
            {
                continue;
            }
            for method in methods(class) {
                let Some(line) = signature_line(parsed, method, returns) else {
                    continue;
                };
                let Some(&index) = reported.get(&(file.path.as_str(), line)) else {
                    continue;
                };
                let name = method.name.as_str();
                if protocol {
                    contracts.entry(name).or_default().push((module, class));
                } else {
                    candidates.push((index, name, module, class));
                }
            }
        }
    }

    let mut duplicates = HashSet::new();
    for (index, name, module, class) in candidates {
        if let Some(owners) = contracts.get(name)
            && owners.iter().any(|&(origin, owner)| {
                let scope = Scope {
                    definitions: context.definitions(),
                    origin,
                    module,
                };
                matches_contract(owner, class, &scope)
            })
        {
            duplicates.insert(index);
        }
    }
    let mut index = 0;
    found.retain(|_| {
        index += 1;
        !duplicates.contains(&(index - 1))
    });
}

fn methods(class: &StmtClassDef) -> impl Iterator<Item = &StmtFunctionDef> {
    class.body.iter().filter_map(Stmt::as_function_def_stmt)
}

fn signature_line(parsed: &ParsedSource, method: &StmtFunctionDef, returns: bool) -> Option<usize> {
    let offset = if returns {
        method.returns.as_ref()?.start()
    } else {
        parsed.function_start(method)
    };
    Some(parsed.text.line_at(usize::from(offset)))
}

/// Deliberately narrower than Python's assignability rules. A shared method
/// name, a partial implementation or a wider signature is not enough.
fn matches_contract(contract: &StmtClassDef, class: &StmtClassDef, scope: &Scope<'_, '_>) -> bool {
    methods(contract).all(|required| {
        let mut matches = methods(class).filter(|m| m.name.as_str() == required.name.as_str());
        let Some(actual) = matches.next() else {
            return false;
        };
        matches.next().is_none() && same_signature(required, actual, scope)
    })
}

fn same_signature(
    required: &StmtFunctionDef,
    actual: &StmtFunctionDef,
    scope: &Scope<'_, '_>,
) -> bool {
    let a = &required.parameters;
    let b = &actual.parameters;
    required.is_async == actual.is_async
        && required.decorator_list.len() == actual.decorator_list.len()
        && required
            .decorator_list
            .iter()
            .zip(&actual.decorator_list)
            .all(|(left, right)| scope.same(&left.expression, &right.expression))
        && scope.annotation(required.returns.as_deref(), actual.returns.as_deref())
        && a.posonlyargs.len() == b.posonlyargs.len()
        && a.args.len() == b.args.len()
        && a.kwonlyargs.len() == b.kwonlyargs.len()
        && a.vararg.is_none()
        && b.vararg.is_none()
        && a.kwarg.is_none()
        && b.kwarg.is_none()
        && a.iter_non_variadic_params()
            .zip(b.iter_non_variadic_params())
            .all(|(left, right)| {
                left.parameter.name.as_str() == right.parameter.name.as_str()
                    && scope.annotation(left.parameter.annotation(), right.parameter.annotation())
                    && left.default.is_some() == right.default.is_some()
            })
}

struct Scope<'a, 'b> {
    definitions: &'b Definitions<'a>,
    origin: usize,
    module: usize,
}

impl Scope<'_, '_> {
    fn annotation(&self, left: Option<&Expr>, right: Option<&Expr>) -> bool {
        match (left, right) {
            (None, None) => true,
            (Some(a), Some(b)) => self.same(a, b),
            _ => false,
        }
    }

    fn same(&self, left: &Expr, right: &Expr) -> bool {
        if ComparableExpr::from(left) != ComparableExpr::from(right) {
            return false;
        }
        // Even an identical list[Item] may import Item from different packages.
        let mut names = Bindings {
            scope: self,
            same: true,
        };
        if self.origin != self.module {
            names.visit_expr(left);
        }
        names.same
    }
}

struct Bindings<'a, 'b, 'c> {
    scope: &'c Scope<'a, 'b>,
    same: bool,
}

impl<'a> Visitor<'a> for Bindings<'_, '_, '_> {
    fn visit_expr(&mut self, expr: &'a Expr) {
        let Scope {
            definitions,
            origin,
            module,
        } = *self.scope;
        match expr {
            Expr::Name(_) => {
                self.same &=
                    definitions.qualified(origin, expr) == definitions.qualified(module, expr)
            }
            Expr::StringLiteral(_) => {
                self.same &=
                    definitions.named_types(origin, expr) == definitions.named_types(module, expr)
            }
            _ => visitor::walk_expr(self, expr),
        }
    }
}
