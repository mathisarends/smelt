//! modeling/prefer-str-enum-dispatch: dispatch on string values also spelled elsewhere.
use super::enum_values::{StringEnum, string_enums};
use super::narrow_strings::{Narrowed, enumerated, narrowed_parameters};
use super::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, direct_import_bindings, dotted_name,
};
use crate::checker::analysis::python_target::PythonTarget;
use crate::checker::files::SourceFile;
use crate::checker::rules::dependencies::permits_reference;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{
    CmpOp, ConversionFlag, Expr, InterpolatedStringElement, Operator, Parameter, Pattern, Stmt,
    StmtClassDef, StmtFunctionDef, StmtIf, StmtMatch,
};
use ruff_text_size::{Ranged, TextSize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashMap, HashSet};

const MIN_VALUES: usize = 3;
/// `enum.StrEnum` is new in Python 3.11.
const STR_ENUM: (u64, u64) = (3, 11);

/// Branches that compare one subject with string literals.
struct Dispatch {
    subject: String,
    /// The distinct literals in branch order.
    values: Vec<String>,
    branches: usize,
    function: Option<TextSize>,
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
            // Guard runs and match statements can be collected in different passes.
            finder.found.sort_unstable_by_key(|dispatch| dispatch.start);
            (!finder.found.is_empty()).then_some((module, target, finder.found))
        })
        .collect();
    if per_module.is_empty() {
        return Vec::new();
    }
    let enums = string_enums(context);
    let mut groups = HashMap::<_, Vec<_>>::new();
    let mut wanted = HashSet::new();
    for (module, _, dispatches) in &per_module {
        let package = root(&context.sources[*module].0.module);
        for dispatch in dispatches {
            wanted.extend(dispatch.values.iter().map(String::as_str));
            groups
                .entry((package, dispatch.key()))
                .or_default()
                .push((*module, dispatch));
        }
    }
    let calls: Vec<_> = context
        .sources
        .par_iter()
        .enumerate()
        .flat_map_iter(|(module, (_, parsed))| {
            let mut collector = Calls {
                wanted: &wanted,
                class: None,
                groups: BTreeMap::new(),
            };
            collector.visit_body(&parsed.module().body);
            collector
                .groups
                .into_iter()
                .filter(|(_, sites)| sites.len() >= MIN_VALUES)
                .map(move |(key, sites)| (module, key, sites))
        })
        .collect();
    let mut found = Vec::new();
    for (module, target, dispatches) in &per_module {
        let (file, parsed) = context.sources[*module];
        let package = root(&file.module);
        // Each module can have different import permissions and rule overrides.
        let mut seen = HashSet::new();
        for dispatch in dispatches {
            let key = (package, dispatch.key());
            let peers = &groups[&key];
            if !seen.insert(key) {
                continue;
            }
            let Some(evidence) = dispatch.evidence(context, *module, &enums, peers, &calls) else {
                continue;
            };
            let mut result = finding(file, parsed, dispatch, target, evidence);
            let other_lines: Vec<_> = peers
                .iter()
                .filter(|(index, other)| index == module && other.start != dispatch.start)
                .map(|(_, other)| parsed.text.position(usize::from(other.start)).0)
                .collect();
            if !other_lines.is_empty() {
                let label = if other_lines.len() == 1 {
                    "line"
                } else {
                    "lines"
                };
                let lines = other_lines.iter().map(usize::to_string).collect::<Vec<_>>();
                result.hint.push_str(&format!(
                    " See also {label} {} in this module.",
                    lines.join(", ")
                ));
                result.expected["other_lines"] = json!(other_lines);
            }
            found.push(result);
        }
    }
    found
}

struct Evidence<'a> {
    path: &'a str,
    existing: Option<&'a str>,
    details: Value,
}

impl Dispatch {
    fn key(&self) -> Vec<&str> {
        let mut values: Vec<_> = self.values.iter().map(String::as_str).collect();
        values.sort_unstable();
        values
    }

    fn evidence<'a>(
        &self,
        context: &'a StructureContext<'_>,
        module: usize,
        enums: &'a [StringEnum<'_>],
        peers: &[(usize, &Dispatch)],
        calls: &[(usize, Slot, Sites<'_>)],
    ) -> Option<Evidence<'a>> {
        let package = root(&context.sources[module].0.module);
        let mut matching = enums.iter().filter(|item| {
            root(&item.name) == package
                && self.values.iter().all(|value| item.values.contains(value))
        });
        if let Some(item) = matching.next() {
            // Do not pick a type arbitrarily or suggest another enum when several fit.
            if matching.next().is_some() || !available(context, module, &item.name) {
                return None;
            }
            return Some(Evidence {
                path: item.path,
                existing: Some(&item.name),
                details: json!({"kind": "enum", "path": item.path, "line": item.line}),
            });
        }
        if let Some(&(index, other)) = peers
            .iter()
            .find(|(index, other)| *index != module || other.function != self.function)
        {
            let (source, code) = context.sources[index];
            let (line, _) = code.text.position(usize::from(other.start));
            return Some(Evidence {
                path: &source.path,
                existing: None,
                details: json!({"kind": "dispatch", "path": source.path, "line": line}),
            });
        }
        calls.iter().find_map(|(index, key, sites)| {
            let (source, code) = context.sources[*index];
            if *index == module || root(&source.module) != package {
                return None;
            }
            let lines = self
                .values
                .iter()
                .map(|value| {
                    let start = sites.get(value.as_str())?;
                    Some(code.text.position(usize::from(*start)).0)
                })
                .collect::<Option<Vec<_>>>()?;
            Some(Evidence {
                path: &source.path,
                existing: None,
                details: json!({
                    "kind": "calls", "path": source.path, "lines": lines,
                    "callee": key.callee, "argument": key.position + 1, "prefix": key.prefix
                }),
            })
        })
    }
}

/// A matching set of strings does not justify adding a dependency. Require
/// the enum or its module to be in scope without adding any imports.
fn available(context: &StructureContext<'_>, module: usize, qualified: &str) -> bool {
    let (file, parsed) = context.sources[module];
    let Some((owner, _)) = qualified.rsplit_once('.') else {
        return false;
    };
    if file.module == owner {
        return true;
    }
    if !permits_reference(context.model, context.contracts, &file.module, qualified) {
        return false;
    }
    let tree = parsed.module();
    let bindings = direct_import_bindings(tree, &file.module, file.is_package);
    let counts = BindingCounts::new(tree, Coverage::Full);
    if counts.get("*") != 0 {
        return false;
    }
    if bindings
        .iter()
        .any(|(local, target)| (target == qualified || target == owner) && counts.get(local) == 1)
    {
        return true;
    }
    // A plain dotted import binds only the first component in the namespace.
    counts.get(root(owner)) == 1
        && tree.body.iter().any(|statement| {
            matches!(statement, Stmt::Import(node) if node.names.iter().any(|alias| {
                alias.asname.is_none() && alias.name.as_str() == owner
            }))
        })
}

fn root(module: &str) -> &str {
    module.split('.').next().unwrap_or(module)
}

/// Group calls within a module and class, without claiming to resolve the callee.
#[derive(Eq, PartialEq, Ord, PartialOrd)]
struct Slot {
    class: Option<TextSize>,
    callee: String,
    position: usize,
    prefix: Option<String>,
}

type Sites<'a> = BTreeMap<&'a str, TextSize>;

struct Calls<'a, 'v> {
    wanted: &'v HashSet<&'v str>,
    class: Option<TextSize>,
    groups: BTreeMap<Slot, Sites<'a>>,
}

impl<'a> Visitor<'a> for Calls<'a, '_> {
    fn visit_stmt(&mut self, stmt: &'a Stmt) {
        let previous = self.class;
        if let Stmt::ClassDef(node) = stmt {
            self.class = Some(node.start());
        }
        visitor::walk_stmt(self, stmt);
        self.class = previous;
    }

    fn visit_expr(&mut self, expr: &'a Expr) {
        if let Expr::Call(call) = expr {
            for (position, arg) in call.arguments.args.iter().enumerate() {
                if arg.is_starred_expr() {
                    break;
                }
                if let Some((value, prefix)) = argument(arg)
                    && self.wanted.contains(value)
                    && let Some(callee) = dotted_name(&call.func)
                {
                    let key = Slot {
                        class: self.class,
                        callee,
                        position,
                        prefix,
                    };
                    self.groups
                        .entry(key)
                        .or_default()
                        .entry(value)
                        .or_insert(arg.start());
                }
            }
        }
        visitor::walk_expr(self, expr);
    }
}

/// A literal or a complete path after one common base, as in f"{base}/bridge/state".
fn argument(expr: &Expr) -> Option<(&str, Option<String>)> {
    match expr {
        Expr::StringLiteral(text) => Some((text.value.to_str(), None)),
        Expr::FString(text) if !text.value.is_implicit_concatenated() => {
            let f = text.value.f_strings().next()?;
            let [
                InterpolatedStringElement::Interpolation(base),
                InterpolatedStringElement::Literal(tail),
            ] = &*f.elements
            else {
                return None;
            };
            if base.debug_text.is_some()
                || base.format_spec.is_some()
                || base.conversion != ConversionFlag::None
            {
                return None;
            }
            Some((
                tail.value.strip_prefix('/')?,
                Some(dotted_name(&base.expression)?),
            ))
        }
        _ => None,
    }
}

fn finding(
    file: &SourceFile,
    parsed: &ParsedSource,
    dispatch: &Dispatch,
    target: &PythonTarget,
    evidence: Evidence<'_>,
) -> StructureFinding {
    let quoted: Vec<String> = dispatch
        .values
        .iter()
        .map(|value| format!("{value:?}"))
        .collect();
    let subject = dispatch.subject.as_str();
    let hint = match evidence.existing {
        Some(item) => format!(
            "Compare {subject} with the members of {} instead of repeating their string values.",
            item
        ),
        None => format!(
            "If the project owns these values, use a shared StrEnum for {subject} and the matching strings in {}. Preserve the strings and the fallback branch.",
            evidence.path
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
            "enum": evidence.existing,
            "evidence": evidence.details,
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
                function: finder.functions.last().map(|f| f.start()),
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
        if branches >= 2 && values.len() >= MIN_VALUES && !self.typed(&node.subject) {
            self.found.push(Dispatch {
                subject: dotted_name(&node.subject).unwrap_or_default(),
                values,
                branches,
                function: self.functions.last().map(|f| f.start()),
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
