//! Keep a signature finding at its project Protocol. Only collapse findings
//! that were actually emitted under the same rule and the applicable policies.
use super::StructureContext;
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::nodes::parse_eval;
use crate::checker::analysis::ordering::UNION_BUILTINS;
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::comparable::ComparableExpr;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::Ranged;
use serde_json::Value;
use std::collections::{HashMap, HashSet};

const PROTOCOLS: [&str; 2] = ["typing.Protocol", "typing_extensions.Protocol"];
const LITERALS: [&str; 2] = ["typing.Literal", "typing_extensions.Literal"];
const BUILTIN_DECORATORS: [&str; 3] = ["classmethod", "property", "staticmethod"];

/// A callable conversion would remove the named method from this interface.
pub(super) fn single_method_contracts<'a>(
    context: &StructureContext<'a>,
) -> HashMap<&'a str, Vec<(usize, &'a StmtFunctionDef)>> {
    let mut contracts = HashMap::<_, Vec<_>>::new();
    for (module, (_, parsed)) in context.sources.iter().enumerate() {
        for class in parsed
            .module()
            .body
            .iter()
            .filter_map(Stmt::as_class_def_stmt)
        {
            if let [base] = class.bases()
                && context.definitions().is_one_of(module, base, &PROTOCOLS)
                && methods_only(class)
            {
                let mut members = methods(class);
                if let (Some(method), None) = (members.next(), members.next()) {
                    contracts
                        .entry(method.name.as_str())
                        .or_default()
                        .push((module, method));
                }
            }
        }
    }
    contracts
}

fn methods_only(class: &StmtClassDef) -> bool {
    class
        .body
        .iter()
        .all(|stmt| matches!(stmt, Stmt::FunctionDef(_) | Stmt::Pass(_) | Stmt::Expr(_)))
}

pub(super) fn implements(
    definitions: &Definitions<'_>,
    (origin, required): (usize, &StmtFunctionDef),
    (module, actual): (usize, &StmtFunctionDef),
) -> bool {
    same_signature(
        required,
        actual,
        &Scope {
            definitions,
            origin,
            module,
        },
    )
}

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
    let mut contracts = HashMap::<&str, Vec<Contract<'_>>>::new();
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
            if protocol && (class.bases().len() != 1 || !methods_only(class)) {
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
                    contracts.entry(name).or_default().push(Contract {
                        index,
                        module,
                        class,
                    });
                } else {
                    candidates.push((index, name, module, class));
                }
            }
        }
    }

    let mut duplicates = HashSet::new();
    for (index, name, module, class) in candidates {
        if let Some(owners) = contracts.get(name)
            && owners.iter().any(|owner| {
                let scope = Scope {
                    definitions: context.definitions(),
                    origin: owner.module,
                    module,
                };
                // Under another limit the implementation breaks a contract of its own.
                limit(&found[owner.index]) == limit(&found[index])
                    && matches_contract(owner.class, class, &scope)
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

/// A project Protocol with a method that was reported as `found[index]`.
struct Contract<'a> {
    index: usize,
    module: usize,
    class: &'a StmtClassDef,
}

fn limit(violation: &Violation) -> Option<&Value> {
    violation.expected.get("max_positional_parameters")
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

impl Bindings<'_, '_, '_> {
    /// Whether both modules bind the name to one definition. A name neither module is
    /// known to bind, such as one behind a star import, may differ between them.
    fn shared(&self, name: &Expr) -> bool {
        let Scope {
            definitions,
            origin,
            module,
        } = *self.scope;
        let Some(left) = definitions.qualified(origin, name) else {
            return false;
        };
        let known = left.strip_prefix("builtins.").is_none_or(|builtin| {
            UNION_BUILTINS.contains(&builtin) || BUILTIN_DECORATORS.contains(&builtin)
        });
        known && definitions.qualified(module, name) == Some(left)
    }
}

impl<'a> Visitor<'a> for Bindings<'_, '_, '_> {
    fn visit_expr(&mut self, expr: &'a Expr) {
        match expr {
            Expr::Name(_) => self.same &= self.shared(expr),
            Expr::StringLiteral(text) => match parse_eval(text.value.to_str()) {
                Some(parsed) => Visitor::visit_expr(self, parsed.expr()),
                None => self.same = false,
            },
            // The strings of a Literal are values, not annotations.
            Expr::Subscript(item)
                if self
                    .scope
                    .definitions
                    .is_one_of(self.scope.origin, &item.value, &LITERALS) =>
            {
                self.visit_expr(&item.value);
            }
            _ => visitor::walk_expr(self, expr),
        }
    }
}
