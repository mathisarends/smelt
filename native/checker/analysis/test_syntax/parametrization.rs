//! Direct pytest decorators. A single string name receives each entire row,
//! while a sequence of names unpacks each row, even with just one name.
use super::TestFunction;
use crate::checker::analysis::nodes::{is_constant, is_literal};
use ruff_python_ast::{Arguments, Decorator, Expr, Stmt};
use ruff_text_size::{Ranged, TextSize};
use std::collections::HashSet;

struct Parametrization<'a> {
    decorator: &'a Decorator,
    arguments: &'a Arguments,
    names: Vec<&'a str>,
    single: bool,
}

fn decorators<'a>(test: &TestFunction<'a>) -> impl Iterator<Item = Parametrization<'a>> {
    test.node.decorator_list.iter().filter_map(|decorator| {
        let Expr::Call(call) = &decorator.expression else {
            return None;
        };
        if test.call_name(&decorator.expression) != Some("pytest.mark.parametrize") {
            return None;
        }
        let arguments = &call.arguments;
        if arguments
            .find_keyword("indirect")
            .is_some_and(|item| !is_false(&item.value))
        {
            return None;
        }
        let argnames = arguments
            .args
            .first()
            .or_else(|| arguments.find_keyword("argnames").map(|item| &item.value))?;
        let names = match argnames {
            Expr::StringLiteral(text) => text
                .value
                .to_str()
                .split(',')
                .map(str::trim)
                .filter(|name| !name.is_empty())
                .collect(),
            other => sequence(other)?
                .iter()
                .filter_map(|item| {
                    item.as_string_literal_expr()
                        .map(|text| text.value.to_str())
                })
                .collect(),
        };
        Some(Parametrization {
            decorator,
            arguments,
            names,
            single: argnames.is_string_literal_expr(),
        })
    })
}

fn is_false(value: &Expr) -> bool {
    matches!(value, Expr::BooleanLiteral(flag) if !flag.value)
}

fn sequence(value: &Expr) -> Option<&[Expr]> {
    match value {
        Expr::List(item) => Some(&item.elts),
        Expr::Tuple(item) => Some(&item.elts),
        _ => None,
    }
}

impl Parametrization<'_> {
    // The existing guarded-statement review also accepts partial name lists.
    // Reconstruct rows and expectations only when the whole signature is known.
    fn unambiguous(&self, test: &TestFunction<'_>) -> bool {
        let args = self.arguments;
        !self.names.is_empty()
            && !args.args.iter().any(Expr::is_starred_expr)
            && !args.keywords.iter().any(|kw| kw.arg.is_none())
            && args.args.get(2).is_none_or(is_false)
            && args.find_argument_value("argvalues", 1).is_some()
            && args
                .find_argument_value("argnames", 0)
                .and_then(sequence)
                .is_none_or(|items| items.len() == self.names.len())
            && self.names.iter().all(|name| declares(test, name))
            && self.names.iter().collect::<HashSet<_>>().len() == self.names.len()
    }
}

fn declares(test: &TestFunction<'_>, name: &str) -> bool {
    test.node
        .parameters
        .iter_non_variadic_params()
        .any(|item| item.parameter.name.as_str() == name)
}

pub(super) fn parametrized_names<'a>(
    test: &TestFunction<'a>,
    require_complete: bool,
) -> HashSet<&'a str> {
    decorators(test)
        .filter(|table| !require_complete || table.unambiguous(test))
        .flat_map(|table| table.names)
        .filter(|name| declares(test, name))
        .collect()
}

pub struct CaseFinding<'a> {
    pub decorator: TextSize,
    pub parameters: Vec<&'a str>,
    pub cases: usize,
    pub rows: Vec<TextSize>,
}

pub enum CaseReview {
    MissingId { max_string_length: Option<usize> },
    Redundant,
}

pub fn case_findings<'a>(test: &TestFunction<'a>, review: &CaseReview) -> Vec<CaseFinding<'a>> {
    decorators(test)
        .filter_map(|table| {
            if !table.unambiguous(test) || table.arguments.find_argument_value("ids", 3).is_some() {
                return None;
            }
            let rows = sequence(table.arguments.find_argument_value("argvalues", 1)?)?;
            let affected = match review {
                CaseReview::MissingId { max_string_length } => {
                    let mut affected = Vec::new();
                    for row in rows {
                        let (values, named) = table.values(test, row)?;
                        if !named && opaque(values, *max_string_length) {
                            affected.push(row.start());
                        }
                    }
                    if affected.len() < 2 {
                        return None;
                    }
                    affected
                }
                CaseReview::Redundant => {
                    let [row] = rows else { return None };
                    if test.node.decorator_list.len() != 1
                        || test.fixture_setup
                        || table.arguments.len() != 2
                        || table.names.len() != 1
                        || row.is_call_expr()
                    {
                        return None;
                    }
                    let ([value], _) = table.values(test, row)? else {
                        return None;
                    };
                    if !scalar(value) {
                        return None;
                    }
                    vec![row.start()]
                }
            };
            Some(CaseFinding {
                decorator: table.decorator.start(),
                parameters: table.names,
                cases: rows.len(),
                rows: affected,
            })
        })
        .collect()
}

impl Parametrization<'_> {
    fn values<'a>(&self, test: &TestFunction<'_>, row: &'a Expr) -> Option<(&'a [Expr], bool)> {
        let (values, named) = if let Expr::Call(call) = row
            && test.call_name(row) == Some("pytest.param")
        {
            if call.arguments.keywords.iter().any(|kw| kw.arg.is_none()) {
                return None;
            }
            (
                &*call.arguments.args,
                call.arguments.find_keyword("id").is_some(),
            )
        } else if self.single && self.names.len() == 1 {
            (std::slice::from_ref(row), false)
        } else {
            (sequence(row)?, false)
        };
        (values.len() == self.names.len() && !values.iter().any(Expr::is_starred_expr))
            .then_some((values, named))
    }
}

pub(super) fn scalar(value: &Expr) -> bool {
    (is_constant(value) && !value.is_ellipsis_literal_expr())
        || (value.is_unary_op_expr() && is_literal(value))
}

fn opaque(values: &[Expr], limit: Option<usize>) -> bool {
    if let ([value], Some(maximum)) = (values, limit) {
        match value {
            Expr::StringLiteral(text) => return text.value.to_str().chars().count() > maximum,
            Expr::BytesLiteral(data) => return data.value.bytes().count() > maximum,
            _ => {}
        }
    }
    values.iter().all(|value| {
        matches!(
            value,
            Expr::List(_) | Expr::Tuple(_) | Expr::Set(_) | Expr::Dict(_)
        )
    })
}

pub(super) fn custom_ids(body: &[Stmt]) -> bool {
    body.iter().any(|stmt| matches!(stmt, Stmt::FunctionDef(node) if node.name.as_str() == "pytest_make_parametrize_id"))
}
