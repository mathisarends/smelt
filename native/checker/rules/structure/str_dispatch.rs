//! modeling/prefer-str-enum-dispatch: three or more branches that compare one name with
//! different string literals.
use super::enum_values::{StringEnum, string_enums};
use super::narrow_strings::{Narrowed, enumerated, narrowed_parameters};
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::dotted_name;
use crate::checker::analysis::python_target::PythonTarget;
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    CmpOp, Expr, Operator, Parameter, Pattern, Stmt, StmtClassDef, StmtFunctionDef, StmtIf,
    StmtMatch,
};
use ruff_text_size::{Ranged, TextSize};
use serde_json::json;

const MIN_VALUES: usize = 3;
/// `enum.StrEnum` is new in Python 3.11.
const STR_ENUM: (u64, u64) = (3, 11);

/// Branches that compare one subject with string literals.
struct Dispatch {
    subject: String,
    /// The distinct literals in branch order.
    values: Vec<String>,
    branches: usize,
    start: TextSize,
}

/// Report each dispatch outside the parameters that typing/prefer-narrow-string-parameter
/// reports where `narrows` says it applies, so one decision gets one piece of advice.
pub(super) fn check(
    context: &StructureContext<'_>,
    narrows: &(dyn Fn(&SourceFile) -> bool + Sync),
) -> Vec<StructureFinding> {
    let narrowed = if context.sources.iter().any(|(file, _)| narrows(file)) {
        narrowed_parameters(context.sources)
    } else {
        Vec::new()
    };
    let per_module: Vec<(usize, PythonTarget, Vec<Dispatch>)> = context
        .sources
        .par_iter()
        .enumerate()
        .filter_map(|(module, (file, parsed))| {
            let target = context.targets.for_path(&file.absolute);
            if target.below(STR_ENUM.0, STR_ENUM.1) {
                return None;
            }
            let skipped = narrowed
                .get(module)
                .filter(|_| narrows(file))
                .map_or(&[][..], Vec::as_slice);
            let mut finder = Finder {
                functions: Vec::new(),
                classes: Vec::new(),
                narrowed: skipped,
                found: Vec::new(),
            };
            finder.visit_body(&parsed.module().body);
            (!finder.found.is_empty()).then_some((module, target, finder.found))
        })
        .collect();
    if per_module.is_empty() {
        return Vec::new();
    }
    let enums = string_enums(context);
    let mut found = Vec::new();
    for (module, target, dispatches) in per_module {
        let (file, parsed) = context.sources[module];
        for dispatch in &dispatches {
            found.push(finding(file, parsed, dispatch, &target, &enums));
        }
    }
    found
}

fn finding(
    file: &SourceFile,
    parsed: &ParsedSource,
    dispatch: &Dispatch,
    target: &PythonTarget,
    enums: &[StringEnum<'_>],
) -> StructureFinding {
    let quoted: Vec<String> = dispatch
        .values
        .iter()
        .map(|value| format!("{value:?}"))
        .collect();
    let subject = dispatch.subject.as_str();
    let shared = enums
        .iter()
        .filter(|item| {
            dispatch
                .values
                .iter()
                .all(|value| item.values.contains(value))
        })
        .min_by_key(|item| (item.values.len(), item.name.as_str()));
    let hint = match shared {
        Some(item) => format!(
            "Compare {subject} with the members of {} instead of repeating their string values.",
            item.name
        ),
        None => format!(
            "If these are the values the code recognizes, name them in a shared StrEnum and compare {subject} with its members; keep the exact strings and the branch for other input."
        ),
    };
    let (line, column) = parsed.text.position(usize::from(dispatch.start));
    StructureFinding {
        message: format!(
            "{} branches compare {subject} with {}",
            dispatch.branches,
            enumerated(&quoted)
        ),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        source_module: Some(file.module.clone()),
        expected: json!({
            "subject": subject,
            "values": dispatch.values,
            "branches": dispatch.branches,
            "enum": shared.map(|item| item.name.as_str()),
            "python": target.to_json(),
            "automatic_rewrite": false,
        }),
        hint,
        ..StructureFinding::default()
    }
}

/// One branch that compares a stable name with a string literal.
struct Branch<'a> {
    subject: &'a Expr,
    name: String,
    value: &'a str,
    start: TextSize,
}

/// The branches of a run that is still open, with what ends it.
#[derive(Default)]
struct Run<'a> {
    branches: Vec<Branch<'a>>,
}

impl<'a> Run<'a> {
    /// Add `branch`, first closing the run when it compares another subject.
    fn extend(&mut self, branch: Branch<'a>, finder: &mut Finder<'a, '_>) {
        if self
            .branches
            .first()
            .is_some_and(|first| first.name != branch.name)
        {
            self.close(finder);
        }
        self.branches.push(branch);
    }

    fn close(&mut self, finder: &mut Finder<'a, '_>) {
        let branches = std::mem::take(&mut self.branches);
        let Some(first) = branches.first() else {
            return;
        };
        let mut values: Vec<String> = Vec::new();
        for branch in &branches {
            if !values.iter().any(|value| value == branch.value) {
                values.push(branch.value.to_owned());
            }
        }
        if values.len() >= MIN_VALUES && !finder.typed(first.subject) {
            finder.found.push(Dispatch {
                subject: first.name.clone(),
                values,
                branches: branches.len(),
                start: first.start,
            });
        }
    }
}

struct Finder<'a, 'n> {
    functions: Vec<&'a StmtFunctionDef>,
    classes: Vec<&'a StmtClassDef>,
    narrowed: &'n [Narrowed<'a>],
    found: Vec<Dispatch>,
}

impl<'a> Finder<'a, '_> {
    /// Runs of `if`/`elif` branches in one chain, continued by the next statement while
    /// each `if` is a guard without `elif` or `else` that cannot fall through.
    fn chains(&mut self, body: &'a [Stmt]) {
        let mut run = Run::default();
        let mut open = false;
        for statement in body {
            let Stmt::If(node) = statement else {
                run.close(self);
                open = false;
                continue;
            };
            if !open {
                run.close(self);
            }
            for (test, start) in branches(node) {
                match test.and_then(equality) {
                    Some((subject, value)) => run.extend(
                        Branch {
                            subject,
                            name: dotted_name(subject).unwrap_or_default(),
                            value,
                            start,
                        },
                        self,
                    ),
                    None => run.close(self),
                }
            }
            open = node.elif_else_clauses.is_empty()
                && exits(&node.body)
                && equality(&node.test).is_some();
        }
        run.close(self);
    }

    /// A `match` on a stable name whose cases spell string literals.
    fn cases(&mut self, node: &'a StmtMatch) {
        if dotted_name(&node.subject).is_none() {
            return;
        }
        let mut values: Vec<String> = Vec::new();
        let mut branches = 0;
        for case in &node.cases {
            let literals = literals(&case.pattern);
            if literals.is_empty() {
                continue;
            }
            branches += 1;
            for value in literals {
                if !values.iter().any(|known| known == value) {
                    values.push(value.to_owned());
                }
            }
        }
        if values.len() >= MIN_VALUES && !self.typed(&node.subject) {
            self.found.push(Dispatch {
                subject: dotted_name(&node.subject).unwrap_or_default(),
                values,
                branches,
                start: node.start(),
            });
        }
    }

    /// Whether the subject declares a type other than `str`, or is a parameter that
    /// typing/prefer-narrow-string-parameter reports.
    fn typed(&self, subject: &Expr) -> bool {
        match subject {
            Expr::Name(node) => {
                let name = node.id.as_str();
                let Some((function, parameter)) =
                    self.functions.iter().rev().find_map(|function| {
                        parameter(function, name).map(|parameter| (*function, parameter))
                    })
                else {
                    return false;
                };
                let narrowed = self.narrowed.iter().any(|item| {
                    std::ptr::eq(item.method, function) && item.parameter.name.as_str() == name
                });
                narrowed
                    || parameter
                        .annotation
                        .as_deref()
                        .is_some_and(|annotation| !is_str(annotation))
            }
            Expr::Attribute(node) => {
                let on_self =
                    matches!(node.value.as_ref(), Expr::Name(receiver) if receiver.id == "self");
                on_self
                    && self.classes.last().is_some_and(|class| {
                        field_annotations(class, node.attr.as_str())
                            .into_iter()
                            .any(|annotation| !is_str(annotation))
                    })
            }
            _ => false,
        }
    }
}

impl<'a> Visitor<'a> for Finder<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(node) => {
                self.functions.push(node);
                visitor::walk_stmt(self, statement);
                self.functions.pop();
                return;
            }
            Stmt::ClassDef(node) => {
                self.classes.push(node);
                visitor::walk_stmt(self, statement);
                self.classes.pop();
                return;
            }
            Stmt::Match(node) => self.cases(node),
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_body(&mut self, body: &'a [Stmt]) {
        self.chains(body);
        visitor::walk_body(self, body);
    }
}

/// Each test of an `if` statement with where its branch starts; `else` has no test.
fn branches(node: &StmtIf) -> Vec<(Option<&Expr>, TextSize)> {
    let mut found = vec![(Some(node.test.as_ref()), node.start())];
    found.extend(
        node.elif_else_clauses
            .iter()
            .map(|clause| (clause.test.as_ref(), clause.start())),
    );
    found
}

/// `subject == "literal"` or `"literal" == subject` on a name or attribute chain.
fn equality(test: &Expr) -> Option<(&Expr, &str)> {
    let Expr::Compare(node) = test else {
        return None;
    };
    let ([CmpOp::Eq], [left, right]) = (&*node.ops, &*node.operands) else {
        return None;
    };
    [(left, right), (right, left)]
        .into_iter()
        .find_map(|(subject, literal)| match literal {
            Expr::StringLiteral(text) if dotted_name(subject).is_some() => {
                Some((subject, text.value.to_str()))
            }
            _ => None,
        })
}

/// Whether the branch ends in a statement that leaves it, so it cannot fall through.
fn exits(body: &[Stmt]) -> bool {
    matches!(
        body.last(),
        Some(Stmt::Return(_) | Stmt::Raise(_) | Stmt::Continue(_) | Stmt::Break(_))
    )
}

/// The string literals a case pattern spells, alone or in an or-pattern.
fn literals(pattern: &Pattern) -> Vec<&str> {
    match pattern {
        Pattern::MatchValue(node) => match node.value.as_ref() {
            Expr::StringLiteral(text) => vec![text.value.to_str()],
            _ => Vec::new(),
        },
        Pattern::MatchOr(node) => node.patterns.iter().flat_map(literals).collect(),
        _ => Vec::new(),
    }
}

fn parameter<'a>(function: &'a StmtFunctionDef, name: &str) -> Option<&'a Parameter> {
    let parameters = &function.parameters;
    parameters
        .posonlyargs
        .iter()
        .chain(&parameters.args)
        .chain(&parameters.kwonlyargs)
        .map(|item| &item.parameter)
        .chain(parameters.vararg.as_deref())
        .chain(parameters.kwarg.as_deref())
        .find(|parameter| parameter.name.as_str() == name)
}

/// The annotations of `field` in the class body and of `self.field` in its methods.
fn field_annotations<'a>(class: &'a StmtClassDef, field: &str) -> Vec<&'a Expr> {
    let mut fields = Fields {
        field,
        found: Vec::new(),
    };
    for statement in &class.body {
        match statement {
            Stmt::AnnAssign(node) if matches!(node.target.as_ref(), Expr::Name(target) if target.id == field) =>
            {
                fields.found.push(&node.annotation);
            }
            Stmt::FunctionDef(function) => fields.visit_body(&function.body),
            _ => {}
        }
    }
    fields.found
}

struct Fields<'a, 'n> {
    field: &'n str,
    found: Vec<&'a Expr>,
}

impl<'a> Visitor<'a> for Fields<'a, '_> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::AnnAssign(node) => {
                if let Expr::Attribute(target) = node.target.as_ref()
                    && target.attr.as_str() == self.field
                    && matches!(target.value.as_ref(), Expr::Name(receiver) if receiver.id == "self")
                {
                    self.found.push(&node.annotation);
                }
            }
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }
}

/// `str`, optionally with `None`.
fn is_str(annotation: &Expr) -> bool {
    match annotation {
        Expr::Name(_) | Expr::Attribute(_) => {
            dotted_name(annotation).is_some_and(|name| name == "str" || name == "builtins.str")
        }
        Expr::BinOp(node) if node.op == Operator::BitOr => {
            (is_str(&node.left) && node.right.is_none_literal_expr())
                || (node.left.is_none_literal_expr() && is_str(&node.right))
        }
        Expr::Subscript(node) => {
            dotted_name(&node.value).is_some_and(|name| name.rsplit('.').next() == Some("Optional"))
                && is_str(&node.slice)
        }
        Expr::StringLiteral(text) => text.value.to_str().trim() == "str",
        _ => false,
    }
}
