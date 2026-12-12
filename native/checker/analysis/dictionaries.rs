//! Syntactic facts about literal dictionaries. Never guess keys from an annotation.
use super::bindings::{annotation_name, qualified_name};
use ruff_python_ast::{Expr, ExprDict, Stmt};
use std::collections::{BTreeSet, HashMap};

pub fn string_keys(dict: &ExprDict) -> Option<BTreeSet<&str>> {
    dict.items
        .iter()
        .map(|item| match item.key.as_ref()? {
            Expr::StringLiteral(key) => Some(key.value.to_str()),
            _ => None,
        })
        .collect()
}

/// A single name bound directly to a dictionary, without a named record type.
pub fn assignment<'a>(
    statement: &'a Stmt,
    bindings: &HashMap<String, String>,
) -> Option<(&'a str, &'a ExprDict)> {
    let (target, value) = match statement {
        Stmt::Assign(node) if node.targets.len() == 1 => (&node.targets[0], node.value.as_ref()),
        Stmt::AnnAssign(node) if plain_mapping(&node.annotation, bindings) => {
            (node.target.as_ref(), node.value.as_deref()?)
        }
        _ => return None,
    };
    match (target, value) {
        (Expr::Name(name), Expr::Dict(dict)) => Some((name.id.as_str(), dict)),
        _ => None,
    }
}

pub fn plain_mapping(annotation: &Expr, bindings: &HashMap<String, String>) -> bool {
    if matches!(annotation, Expr::StringLiteral(_))
        || !matches!(
            annotation_name(annotation, bindings).as_deref(),
            Some("builtins.dict" | "typing.Dict" | "typing.Mapping" | "collections.abc.Mapping")
        )
    {
        return false;
    }
    let Expr::Subscript(subscript) = annotation else {
        return true;
    };
    let Expr::Tuple(arguments) = subscript.slice.as_ref() else {
        return false;
    };
    matches!(arguments.elts.as_slice(), [key_type, _] if qualified_name(key_type, bindings).as_deref() == Some("builtins.str"))
}
