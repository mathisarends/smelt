//! pydantic/prefer-copy-replace: copies whose changed fields no type checker can check.
use super::returned_self::generic_returns;
use crate::checker::analysis::bindings::{BindingCounts, Coverage, direct_import_bindings};
use crate::checker::analysis::edits::{add_import, fix};
use crate::checker::files::{KEYWORDS, is_identifier};
use crate::checker::rules::{Finding, RuleInput};
use crate::checker::source::ParsedSource;
use crate::checker::violation::Violation;
use ruff_python_ast::token::TokenKind;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, ExprDict, Stmt, StmtClassDef};
use ruff_text_size::{Ranged, TextRange, TextSize};
use serde_json::{Value, json};
use std::collections::HashSet;

/// `copy.replace` and `BaseModel.__replace__` exist from Python 3.13 on.
const COPY_REPLACE: (u64, u64) = (3, 13);
const HINT: &str = "Pass the changes as keywords: copy.replace(model, field=value).";

pub fn check(input: &RuleInput<'_>) -> Vec<Violation> {
    let target = input.targets.for_path(&input.source.absolute);
    if target.minimum.is_none_or(|minimum| minimum < COPY_REPLACE) {
        return Vec::new();
    }
    let mut copies = Copies::default();
    copies.visit_body(&input.parsed.module().body);
    if copies.found.is_empty() {
        return Vec::new();
    }
    // copy.replace can widen Self or a type variable to its bound.
    let kept = generic_returns(input.parsed);
    copies
        .found
        .retain(|copy| !kept.contains(&copy.call.range()));
    let spellings = Spellings::new(input, &copies.classes);
    copies
        .found
        .iter()
        .map(|copy| finding(input, copy, spellings.at(copy).as_ref()))
        .collect()
}

/// `model.model_copy(update={"field": value})`.
struct ModelCopy<'a> {
    call: &'a ExprCall,
    model: &'a Expr,
    update: &'a ExprDict,
    fields: Vec<Field<'a>>,
    /// The class whose body evaluates the call, so its members hide module names.
    class: Option<&'a StmtClassDef>,
}

struct Field<'a> {
    name: &'a str,
    key: TextRange,
    value: TextRange,
}

#[derive(Default)]
struct Copies<'a> {
    found: Vec<ModelCopy<'a>>,
    classes: Vec<&'a StmtClassDef>,
    class: Option<&'a StmtClassDef>,
}

impl<'a> Visitor<'a> for Copies<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        // Decorators, defaults, annotations and bases belong to the scope around the body.
        let (decorators, type_params, body) = match statement {
            Stmt::FunctionDef(node) => (&node.decorator_list, &node.type_params, &node.body),
            Stmt::ClassDef(node) => (&node.decorator_list, &node.type_params, &node.body),
            _ => return visitor::walk_stmt(self, statement),
        };
        for decorator in decorators {
            self.visit_decorator(decorator);
        }
        if let Some(type_params) = type_params {
            self.visit_type_params(type_params);
        }
        if let Stmt::FunctionDef(node) = statement {
            self.visit_parameters(&node.parameters);
            if let Some(returns) = &node.returns {
                self.visit_annotation(returns);
            }
        }
        let class = statement.as_class_def_stmt();
        if let Some(class) = class {
            self.classes.push(class);
            if let Some(arguments) = &class.arguments {
                self.visit_arguments(arguments);
            }
        }
        let outer = std::mem::replace(&mut self.class, class);
        self.visit_body(body);
        self.class = outer;
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression {
            self.found.extend(model_copy(call, self.class));
        }
        visitor::walk_expr(self, expression);
    }
}

fn model_copy<'a>(call: &'a ExprCall, class: Option<&'a StmtClassDef>) -> Option<ModelCopy<'a>> {
    let method = call.func.as_attribute_expr()?;
    if method.attr.as_str() != "model_copy" || is_super(&method.value) {
        return None;
    }
    let ([], [only]) = (&*call.arguments.args, &*call.arguments.keywords) else {
        return None;
    };
    if only.arg.as_ref()?.as_str() != "update" {
        return None;
    }
    let update = only.value.as_dict_expr()?;
    let fields: Vec<Field<'_>> = update
        .items
        .iter()
        .map(|item| {
            let key = item.key.as_ref()?.as_string_literal_expr()?;
            let name = key.value.to_str();
            (is_identifier(name) && !KEYWORDS.contains(&name)).then(|| Field {
                name,
                key: key.range(),
                value: item.value.range(),
            })
        })
        .collect::<Option<_>>()?;
    let distinct: HashSet<&str> = fields.iter().map(|field| field.name).collect();
    (!fields.is_empty() && distinct.len() == fields.len()).then_some(ModelCopy {
        call,
        model: &method.value,
        update,
        fields,
        class,
    })
}

/// An override calls `super().model_copy(...)`, and `super()` cannot be passed on.
fn is_super(model: &Expr) -> bool {
    model
        .as_call_expr()
        .and_then(|call| call.func.as_name_expr())
        .is_some_and(|name| name.id.as_str() == "super")
}

/// How a call can spell `copy.replace`, and the edit that imports it.
struct ReplaceFunction {
    name: String,
    import: Option<Value>,
}

/// The spellings of `copy.replace` that the names of the module leave open.
#[derive(Default)]
struct Spellings<'a> {
    /// The local name each import binds, with the function it leads to.
    imported: Vec<(&'a str, String)>,
    /// The edit that adds `import copy`, unless the module binds that name.
    import: Option<Value>,
}

impl<'a> Spellings<'a> {
    fn new(input: &RuleInput<'a>, classes: &[&'a StmtClassDef]) -> Self {
        let module = input.parsed.module();
        let bound = BindingCounts::new(module, Coverage::Full);
        if bound.get("*") > 0 {
            return Self::default();
        }
        // A method named copy hides no import from the functions of the module.
        let members: Vec<_> = classes
            .iter()
            .map(|class| BindingCounts::of_class(class))
            .collect();
        let outside_classes = |name: &str| {
            bound.get(name) - members.iter().map(|class| class.get(name)).sum::<usize>()
        };
        let imported =
            direct_import_bindings(module, &input.source.module, input.source.is_package)
                .into_iter()
                .filter(|(local, _)| outside_classes(local) == 1)
                .filter_map(|(local, target)| match target.as_str() {
                    "copy" => Some((local, format!("{local}.replace"))),
                    "copy.replace" => Some((local, local.to_owned())),
                    _ => None,
                })
                .collect();
        Self {
            imported,
            import: (outside_classes("copy") == 0).then(|| add_import(input.parsed, "copy")),
        }
    }

    fn at(&self, copy: &ModelCopy<'_>) -> Option<ReplaceFunction> {
        let members = copy.class.map(BindingCounts::of_class);
        let visible = |name: &str| members.as_ref().is_none_or(|class| class.get(name) == 0);
        let imported = self
            .imported
            .iter()
            .filter(|(local, _)| visible(local))
            .map(|(_, function)| function)
            .min();
        if let Some(name) = imported {
            return Some(ReplaceFunction {
                name: name.clone(),
                import: None,
            });
        }
        let import = self.import.clone().filter(|_| visible("copy"))?;
        Some(ReplaceFunction {
            name: "copy.replace".to_owned(),
            import: Some(import),
        })
    }
}

fn finding(
    input: &RuleInput<'_>,
    copy: &ModelCopy<'_>,
    replace: Option<&ReplaceFunction>,
) -> Violation {
    let names: Vec<&str> = copy.fields.iter().map(|field| field.name).collect();
    let repair = replace.and_then(|replace| rewrite(input, copy, replace));
    let (line, column) = input.place(copy.call.start());
    let noun = if names.len() == 1 { "field" } else { "fields" };
    input.violation(Finding {
        message: format!(
            "model_copy hides {noun} {} from type checkers",
            names.join(", ")
        ),
        line,
        column,
        end_line: None,
        end_column: None,
        expected: json!({
            "fields": names,
            "automatic_rewrite": repair.is_some(),
        }),
        hint: HINT.to_owned(),
        fix: repair,
    })
}

/// Unsafe: another class with a `model_copy` method may not support `copy.replace`.
fn rewrite(
    input: &RuleInput<'_>,
    copy: &ModelCopy<'_>,
    replace: &ReplaceFunction,
) -> Option<Value> {
    let text = &input.parsed.text;
    if matches!(copy.model, Expr::Yield(_) | Expr::YieldFrom(_)) {
        return None;
    }
    let opened = copy.update.start() + TextSize::from(1);
    let closed = copy.update.end() - TextSize::from(1);
    let same_line = !text.text[usize::from(opened)..].starts_with(char::is_whitespace);
    let separator = if same_line { ", " } else { "," };
    let expanded = expanded_layout(input.parsed, copy);
    let opening = expanded
        .as_ref()
        .map_or_else(String::new, |layout| format!("\n{}", layout.indentation));
    let mut syntax = vec![
        (
            TextRange::new(copy.call.start(), copy.model.start()),
            format!("{}({opening}", replace.name),
        ),
        (
            TextRange::new(copy.model.end(), opened),
            separator.to_owned(),
        ),
    ];
    for field in &copy.fields {
        let between = text.segment(TextRange::new(field.key.end(), field.value.start()));
        let after_colon = between.split_once(':')?.1;
        let opening = after_colon.trim_start_matches(char::is_whitespace);
        let value = field.value.start() - TextSize::of(opening);
        syntax.push((
            TextRange::new(field.key.start(), value),
            format!("{}=", field.name),
        ));
    }
    if let Some(layout) = expanded {
        syntax.extend(
            layout
                .moved
                .into_iter()
                .map(|old| (old, layout.indentation.clone())),
        );
        let start = text.line_start(text.line_at(usize::from(closed)));
        syntax.push((
            TextRange::new(text_size(start), copy.call.end()),
            format!("{})", layout.closing),
        ));
    } else {
        syntax.push((TextRange::new(closed, copy.call.end()), ")".to_owned()));
    }
    // The replaced ranges hold only syntax, so a hash sign starts a comment.
    if syntax
        .iter()
        .any(|(range, _)| text.segment(*range).contains('#'))
    {
        return None;
    }
    let mut edits: Vec<Value> = replace.import.iter().cloned().collect();
    edits.extend(
        syntax
            .iter()
            .map(|(range, replacement)| text.replace(*range, replacement)),
    );
    Some(fix(
        "unsafe",
        "Pass the changed fields to copy.replace as keywords",
        edits,
    ))
}

/// One argument per line, as Ruff formats a call with a trailing comma.
struct ExpandedLayout {
    /// The indentation of each argument.
    indentation: String,
    /// The indentation of the closing parenthesis.
    closing: String,
    /// The old indentation of the lines that hold the fields.
    moved: Vec<TextRange>,
}

/// The new layout of a dictionary that has one field per line and a trailing comma.
///
/// None for other layouts, which the rewrite joins as they are.
fn expanded_layout(parsed: &ParsedSource, copy: &ModelCopy<'_>) -> Option<ExpandedLayout> {
    let text = &parsed.text;
    let closed = copy.update.end() - TextSize::from(1);
    if text.segment(copy.model.range()).contains('\n') {
        return None;
    }
    let before = |offset: TextSize| {
        let offset = usize::from(offset);
        let lead = &text.text[text.line_start(text.line_at(offset))..offset];
        lead.trim().is_empty().then_some(lead)
    };
    let old = before(copy.fields.first()?.key.start())?;
    let same = |field: &Field<'_>| before(field.key.start()) == Some(old);
    let last = copy.fields.last()?.value.end();
    let trailing_comma = text
        .segment(TextRange::new(last, closed))
        .lines()
        .any(|line| {
            line.split('#')
                .next()
                .is_some_and(|code| code.contains(','))
        });
    if !copy.fields.iter().all(same) || !trailing_comma {
        return None;
    }
    let brace = before(closed)?;
    let end = text.line(text.line_at(usize::from(copy.call.end())));
    let closing = &end[..end.len() - end.trim_start().len()];
    // `update={` has a line of its own unless both brackets close on one line.
    let levels = if brace == closing { 1 } else { 2 };
    let added = old.strip_prefix(closing)?;
    let level = &added[..added.len() / levels];
    if level.is_empty() || level.repeat(levels) != added {
        return None;
    }
    let inside = TextRange::new(copy.update.start(), copy.update.end());
    let strings: Vec<TextRange> = parsed
        .parsed
        .tokens()
        .in_range(inside)
        .iter()
        .filter(|token| {
            matches!(
                token.kind(),
                TokenKind::String | TokenKind::FStringMiddle | TokenKind::TStringMiddle
            )
        })
        .map(Ranged::range)
        .collect();
    let first = text.line_at(usize::from(copy.update.start())) + 1;
    let moved = (first..text.line_at(usize::from(closed)))
        .filter(|line| text.line(*line).starts_with(old))
        .map(|line| text_size(text.line_start(line)))
        // The lines of a multi-line string are its value.
        .filter(|start| {
            !strings
                .iter()
                .any(|string| string.start() < *start && *start < string.end())
        })
        .map(|start| TextRange::at(start, TextSize::of(old)))
        .collect();
    Some(ExpandedLayout {
        indentation: format!("{closing}{level}"),
        closing: closing.to_owned(),
        moved,
    })
}

fn text_size(offset: usize) -> TextSize {
    TextSize::try_from(offset).expect("the parser accepted the size of the source")
}
