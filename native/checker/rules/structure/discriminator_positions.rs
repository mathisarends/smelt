//! modeling/misplaced-discriminator: where a member of a discriminated union declares
//! its discriminator among its own fields.
use super::{StructureContext, StructureFinding, last_segment};
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::discriminated_unions::{Member, own_field};
use crate::checker::analysis::nodes::parse_eval;
use crate::checker::analysis::records::{RECORD_DECORATORS, RecordKind, record_kind};
use ruff_python_ast::{Expr, StmtAnnAssign, StmtClassDef};
use ruff_text_size::Ranged;
use serde_json::json;
use std::collections::HashSet;

/// Annotations whose attribute is no field of an instance.
const NOT_FIELDS: [&str; 3] = [
    "typing.ClassVar",
    "typing_extensions.ClassVar",
    "dataclasses.InitVar",
];
const KEYWORD_ONLY_MARKER: [&str; 1] = ["dataclasses.KW_ONLY"];
/// Calls that describe a field instead of being its default.
const FIELD_CALLS: [&str; 6] = [
    "dataclasses.field",
    "attrs.field",
    "attr.field",
    "attr.ib",
    "pydantic.Field",
    "pydantic.fields.Field",
];
const DEFAULT_KEYWORDS: [&str; 3] = ["default", "default_factory", "factory"];

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let definitions = context.definitions();
    let mut seen: HashSet<(&str, &str)> = HashSet::new();
    let mut found = Vec::new();
    for union in context.discriminated_unions() {
        for member in &union.members {
            if !seen.insert((member.name.as_str(), union.field)) {
                continue;
            }
            let file = context.sources[member.module].0;
            let wanted = context
                .contracts
                .policy_for(&file.module, "discriminator_position")
                .and_then(|policy| policy.value.as_str());
            let Some(wanted) = wanted else {
                continue;
            };
            if let Some(placement) = Placement::of(definitions, member, union.field)
                && !placement.is_at(wanted)
            {
                found.push(finding(context, member, &placement, wanted));
            }
        }
    }
    found
}

/// How a field takes part in the generated constructor.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Role {
    Required,
    Defaulted,
    /// `init=False` or `kw_only=True`: its place does not constrain other fields.
    Unordered,
}

/// Where a class declares its discriminator among the fields it declares itself.
struct Placement<'a> {
    field: &'a StmtAnnAssign,
    name: &'a str,
    /// The zero-based place of the discriminator.
    index: usize,
    fields: usize,
    /// Whether a dataclass decorator generates a positional constructor from the fields.
    ordered: bool,
    role: Role,
    /// The roles of the fields before and after the discriminator.
    others: Vec<Role>,
    /// Whether a `KW_ONLY` marker makes the fields below it keyword-only.
    has_marker: bool,
}

impl<'a> Placement<'a> {
    /// `None` when the class declares fewer than two fields or not this one.
    fn of(definitions: &Definitions<'_>, member: &Member<'a>, name: &'a str) -> Option<Self> {
        let field = own_field(member.class, name)?;
        let module = member.module;
        let model = record_kind(definitions, module, member.class) == Some(RecordKind::Model);
        let mut index = None;
        let mut others = Vec::new();
        let mut has_marker = false;
        for node in member
            .class
            .body
            .iter()
            .filter_map(|statement| statement.as_ann_assign_stmt())
        {
            let Some(target) = node.target.as_name_expr() else {
                continue;
            };
            if is_annotated_as(definitions, module, &node.annotation, &KEYWORD_ONLY_MARKER) {
                has_marker = true;
                continue;
            }
            let private = model && (target.id.starts_with('_') || target.id == "model_config");
            if private || is_annotated_as(definitions, module, &node.annotation, &NOT_FIELDS) {
                continue;
            }
            if std::ptr::eq(node, field) {
                index = Some(others.len());
            } else if has_marker {
                others.push(Role::Unordered);
            } else {
                others.push(role(definitions, module, node));
            }
        }
        let index = index?;
        if others.is_empty() {
            return None;
        }
        Some(Self {
            field,
            name,
            index,
            fields: others.len() + 1,
            ordered: positional_dataclass(definitions, module, member.class),
            role: role(definitions, module, field),
            others,
            has_marker,
        })
    }

    fn is_at(&self, wanted: &str) -> bool {
        match wanted {
            "first" => self.index == 0,
            _ => self.index + 1 == self.fields,
        }
    }

    /// What a dataclass has to change before the field can move to the wanted end: its
    /// constructor takes required fields before fields with a default.
    fn obstacle(&self, wanted: &str) -> Option<&'static str> {
        if !self.ordered {
            return None;
        }
        match wanted {
            "first" => (self.role == Role::Defaulted && self.others.contains(&Role::Required))
                .then_some(
                    " A dataclass field with a default cannot precede a required field: \
                     declare it with field(default=..., init=False) or make the class \
                     keyword-only with kw_only=True.",
                ),
            _ => (self.role == Role::Required
                && !self.has_marker
                && self.others.contains(&Role::Defaulted))
            .then_some(
                " A required dataclass field cannot follow a field with a default: give \
                 it a default or make the class keyword-only with kw_only=True.",
            ),
        }
    }
}

/// Whether `annotation` is one of `names`, bare, subscripted or in quotes.
fn is_annotated_as(
    definitions: &Definitions<'_>,
    module: usize,
    annotation: &Expr,
    names: &[&str],
) -> bool {
    match annotation {
        Expr::StringLiteral(text) => parse_eval(text.value.to_str())
            .is_some_and(|parsed| definitions.is_one_of(module, parsed.expr(), names)),
        other => definitions.is_one_of(module, other, names),
    }
}

fn role(definitions: &Definitions<'_>, module: usize, field: &StmtAnnAssign) -> Role {
    let Some(value) = field.value.as_deref() else {
        return Role::Required;
    };
    let Expr::Call(call) = value else {
        return Role::Defaulted;
    };
    if !definitions.is_one_of(module, &call.func, &FIELD_CALLS) {
        return Role::Defaulted;
    }
    let keyword = |name: &str| {
        call.arguments
            .keywords
            .iter()
            .find(|keyword| keyword.arg.as_ref().is_some_and(|arg| arg.as_str() == name))
            .map(|keyword| &keyword.value)
    };
    let is = |name: &str, wanted: bool| matches!(keyword(name), Some(Expr::BooleanLiteral(flag)) if flag.value == wanted);
    if is("init", false) || is("kw_only", true) {
        Role::Unordered
    } else if DEFAULT_KEYWORDS.iter().any(|name| keyword(name).is_some())
        || !call.arguments.args.is_empty()
    {
        Role::Defaulted
    } else {
        Role::Required
    }
}

/// Whether a dataclass decorator without `kw_only=True` generates the constructor.
fn positional_dataclass(
    definitions: &Definitions<'_>,
    module: usize,
    class: &StmtClassDef,
) -> bool {
    class.decorator_list.iter().any(|decorator| {
        let keyword_only = matches!(&decorator.expression, Expr::Call(call)
        if call.arguments.keywords.iter().any(|keyword| {
            keyword.arg.as_ref().is_some_and(|arg| arg.as_str() == "kw_only")
                && matches!(&keyword.value, Expr::BooleanLiteral(flag) if flag.value)
        }));
        !keyword_only && definitions.is_one_of(module, &decorator.expression, &RECORD_DECORATORS)
    })
}

fn finding(
    context: &StructureContext<'_>,
    member: &Member<'_>,
    placement: &Placement<'_>,
    wanted: &str,
) -> StructureFinding {
    let (file, parsed) = context.sources[member.module];
    let class = last_segment(&member.name);
    let name = placement.name;
    let (line, column) = parsed.text.position(usize::from(placement.field.start()));
    let (end_line, end_column) = parsed.text.position(usize::from(placement.field.end()));
    let obstacle = placement.obstacle(wanted);
    let target = match wanted {
        "first" => "above",
        _ => "below",
    };
    StructureFinding {
        message: format!(
            "{class} declares its discriminator {name:?} as field {} of {}, not {wanted}",
            placement.index + 1,
            placement.fields
        ),
        path: file.path.clone(),
        position: Some((line, column + 1)),
        end_line: Some(end_line),
        end_column: Some(end_column + 1),
        source_module: Some(file.module.clone()),
        expected: json!({
            "class": class,
            "field": name,
            "position": placement.index + 1,
            "fields": placement.fields,
            "discriminator_position": wanted,
            "needs_constructor_change": obstacle.is_some(),
        }),
        hint: format!(
            "Move {name} {target} the other fields of {class}.{} Field order is also the \
             order of positional arguments, class patterns and serialized output; check \
             what relies on it.",
            obstacle.unwrap_or_default()
        ),
        ..StructureFinding::default()
    }
}
