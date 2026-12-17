//! Classes whose annotated attributes are fields, and the libraries that make them so.
use super::definitions::{Definition, Definitions, MAX_HOPS};
use ruff_python_ast::StmtClassDef;

/// Bases whose constructor takes the annotated fields of a class and can validate raw data.
pub const MODELS: [&str; 7] = [
    "pydantic.BaseModel",
    "pydantic.main.BaseModel",
    "pydantic.v1.BaseModel",
    "pydantic.BaseSettings",
    "pydantic.v1.BaseSettings",
    "pydantic_settings.BaseSettings",
    "sqlmodel.SQLModel",
];
/// Other bases whose constructor takes the annotated fields.
pub const RECORDS: [&str; 3] = [
    "typing.NamedTuple",
    "typing_extensions.NamedTuple",
    "msgspec.Struct",
];
pub const RECORD_DECORATORS: [&str; 8] = [
    "dataclasses.dataclass",
    "pydantic.dataclasses.dataclass",
    "attrs.define",
    "attrs.frozen",
    "attrs.mutable",
    "attr.s",
    "attr.define",
    "attr.frozen",
];
pub const TYPED_DICTS: [&str; 2] = ["typing.TypedDict", "typing_extensions.TypedDict"];

/// How a class turns its annotated attributes into fields.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum RecordKind {
    /// Attributes with a leading underscore are private state, not fields.
    Model,
    Plain,
}

/// The kind of record `class` is, or `None` where its attributes are no known fields.
pub fn record_kind(
    definitions: &Definitions<'_>,
    module: usize,
    class: &StmtClassDef,
) -> Option<RecordKind> {
    let decorated = class
        .decorator_list
        .iter()
        .any(|item| definitions.is_one_of(module, &item.expression, &RECORD_DECORATORS));
    if decorated {
        // A subclass of a dataclass adds fields only with a decorator of its own.
        Some(RecordKind::Plain)
    } else if derives_from(definitions, module, class, &MODELS) {
        Some(RecordKind::Model)
    } else if derives_from(definitions, module, class, &RECORDS)
        || derives_from(definitions, module, class, &TYPED_DICTS)
    {
        Some(RecordKind::Plain)
    } else {
        None
    }
}

/// Whether `class` has one of the `names` as a base, directly or through project classes.
pub fn derives_from(
    definitions: &Definitions<'_>,
    module: usize,
    class: &StmtClassDef,
    names: &[&str],
) -> bool {
    derives(definitions, module, class, names, 0)
}

fn derives(
    definitions: &Definitions<'_>,
    module: usize,
    class: &StmtClassDef,
    names: &[&str],
    depth: usize,
) -> bool {
    depth <= MAX_HOPS
        && class.bases().iter().any(|base| {
            let Some(name) = definitions.qualified(module, base) else {
                return false;
            };
            names.contains(&name.as_str())
                || definitions.get(&name).is_some_and(|located| {
                    matches!(located.definition, Definition::Class(node)
                        if derives(definitions, located.module, node, names, depth + 1))
                })
        })
}
