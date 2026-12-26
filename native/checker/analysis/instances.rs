//! Bind a named value to a project record, or to the records a collection holds.
//! Mapping iteration yields keys. Only indexing and explicit value views yield records.
use super::definitions::Definitions;
use super::nodes::parse_eval;
use ruff_python_ast::{Expr, Operator};

#[derive(Clone, Copy)]
pub enum Value<T> {
    Instance(T),
    /// A value read from the record. Writing through it can affect the caller.
    Field(T),
    Mapping(T),
    Sequence(T),
    Iterable(T),
    Items(T),
}

impl<T: Copy> Value<T> {
    pub fn record(self) -> T {
        match self {
            Self::Instance(id)
            | Self::Field(id)
            | Self::Sequence(id)
            | Self::Mapping(id)
            | Self::Iterable(id)
            | Self::Items(id) => id,
        }
    }

    pub fn instance(self) -> Option<T> {
        match self {
            Self::Instance(record) => Some(record),
            _ => None,
        }
    }

    pub fn item(self, slice: &Expr) -> Option<Self> {
        match self {
            Self::Sequence(_) if slice.is_slice_expr() => Some(self),
            Self::Mapping(record) | Self::Sequence(record) => Some(Self::Instance(record)),
            _ => None,
        }
    }

    pub fn mapping_method(self, name: &str) -> Option<Self> {
        let Self::Mapping(record) = self else {
            return None;
        };
        match name {
            "get" | "pop" | "setdefault" => Some(Self::Instance(record)),
            "values" => Some(Self::Iterable(record)),
            "items" => Some(Self::Items(record)),
            _ => None,
        }
    }

    pub fn iterated(self, target: &Expr) -> Option<(&str, Self)> {
        let (target, record) = match (self, target) {
            (Self::Sequence(record) | Self::Iterable(record), _) => (target, record),
            (Self::Items(record), Expr::Tuple(pair)) => {
                let [_, value] = pair.elts.as_slice() else {
                    return None;
                };
                (value, record)
            }
            _ => return None,
        };
        Some((target.as_name_expr()?.id.as_str(), Self::Instance(record)))
    }
}

/// Read one level of known containers. The caller decides which declarations
/// qualify as a record. In particular, a user-defined Dict is not a mapping here.
pub fn annotated<T>(
    definitions: &Definitions<'_>,
    module: usize,
    annotation: &Expr,
    resolve: impl Fn(&Expr) -> Option<T>,
) -> Option<Value<T>> {
    let quoted;
    let annotation = if let Expr::StringLiteral(text) = annotation {
        quoted = parse_eval(text.value.to_str())?;
        quoted.expr()
    } else {
        annotation
    };
    let annotation = underlying(definitions, module, annotation);
    let Expr::Subscript(subscript) = annotation else {
        return resolve(annotation).map(Value::Instance);
    };
    let element = subscript.slice.as_ref();
    let item = |ty: &Expr| resolve(underlying(definitions, module, ty));
    match definitions.qualified(module, &subscript.value)?.as_str() {
        "builtins.dict"
        | "typing.Dict"
        | "typing.Mapping"
        | "typing.MutableMapping"
        | "collections.abc.Mapping"
        | "collections.abc.MutableMapping"
        | "collections.OrderedDict"
        | "collections.defaultdict" => {
            let [_, value] = element.as_tuple_expr()?.elts.as_slice() else {
                return None;
            };
            item(value).map(Value::Mapping)
        }
        "builtins.list"
        | "typing.List"
        | "typing.Sequence"
        | "collections.abc.Sequence"
        | "typing.MutableSequence"
        | "collections.abc.MutableSequence"
        | "collections.deque" => item(element).map(Value::Sequence),
        "builtins.tuple" | "typing.Tuple" => {
            let [value, Expr::EllipsisLiteral(_)] = element.as_tuple_expr()?.elts.as_slice() else {
                return None;
            };
            item(value).map(Value::Sequence)
        }
        "builtins.set"
        | "builtins.frozenset"
        | "typing.Set"
        | "typing.FrozenSet"
        | "typing.Iterable"
        | "typing.Iterator"
        | "typing.Collection"
        | "collections.abc.Iterable"
        | "collections.abc.Iterator"
        | "typing.AsyncIterable"
        | "typing.AsyncIterator"
        | "collections.abc.Collection"
        | "collections.abc.AsyncIterable"
        | "collections.abc.AsyncIterator" => item(element).map(Value::Iterable),
        _ => None,
    }
}

/// A None alternative cannot supply a field or a container item. Other
/// unions do not identify which candidate owns an access.
pub fn underlying<'a>(definitions: &Definitions<'_>, module: usize, mut ty: &'a Expr) -> &'a Expr {
    loop {
        ty = match ty {
            Expr::BinOp(op) if op.op == Operator::BitOr && op.right.is_none_literal_expr() => {
                &op.left
            }
            Expr::BinOp(op) if op.op == Operator::BitOr && op.left.is_none_literal_expr() => {
                &op.right
            }
            Expr::Subscript(item)
                if definitions.is_one_of(module, &item.value, &["typing.Optional"]) =>
            {
                &item.slice
            }
            Expr::Subscript(item)
                if definitions.is_one_of(
                    module,
                    &item.value,
                    &["typing.Annotated", "typing_extensions.Annotated"],
                ) && let Expr::Tuple(args) = item.slice.as_ref()
                    && let Some(value) = args.elts.first() =>
            {
                value
            }
            _ => return ty,
        };
    }
}
