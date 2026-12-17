//! What project functions, methods and classes say about the keywords they accept.
use crate::checker::analysis::definitions::{Definition, Definitions, MAX_HOPS};
use ruff_python_ast::{Expr, Keyword, Parameter, Stmt, StmtClassDef, StmtFunctionDef};

/// Bases whose constructor takes the annotated fields of a class and can validate raw data.
const MODELS: [&str; 7] = [
    "pydantic.BaseModel",
    "pydantic.main.BaseModel",
    "pydantic.v1.BaseModel",
    "pydantic.BaseSettings",
    "pydantic.v1.BaseSettings",
    "pydantic_settings.BaseSettings",
    "sqlmodel.SQLModel",
];
/// Other bases whose constructor takes the annotated fields.
const RECORDS: [&str; 3] = [
    "typing.NamedTuple",
    "typing_extensions.NamedTuple",
    "msgspec.Struct",
];
const RECORD_DECORATORS: [&str; 8] = [
    "dataclasses.dataclass",
    "pydantic.dataclasses.dataclass",
    "attrs.define",
    "attrs.frozen",
    "attrs.mutable",
    "attr.s",
    "attr.define",
    "attr.frozen",
];
/// Bases without a constructor of their own.
const NEUTRAL_BASES: [&str; 5] = [
    "builtins.object",
    "abc.ABC",
    "typing.Generic",
    "typing.Protocol",
    "typing_extensions.Protocol",
];
/// Decorators that keep the parameters of what they decorate.
const TRANSPARENT: [&str; 14] = [
    "abc.abstractmethod",
    "builtins.classmethod",
    "builtins.staticmethod",
    "contextlib.asynccontextmanager",
    "contextlib.contextmanager",
    "functools.cache",
    "functools.lru_cache",
    "functools.total_ordering",
    "typing.final",
    "typing.override",
    "typing.runtime_checkable",
    "typing_extensions.final",
    "typing_extensions.override",
    "warnings.deprecated",
];
const OVERLOADS: [&str; 2] = ["typing.overload", "typing_extensions.overload"];
const TYPED_DICTS: [&str; 2] = ["typing.TypedDict", "typing_extensions.TypedDict"];
const UNPACKS: [&str; 2] = ["typing.Unpack", "typing_extensions.Unpack"];

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Contract {
    /// Every keyword is a declared parameter or field; `model` can validate raw data.
    Declared {
        model: bool,
    },
    /// Any keyword is accepted, so the definition is the place to change.
    Open,
    Unknown,
}

pub(super) struct Callee {
    pub name: String,
    pub contract: Contract,
    pub class: bool,
}

pub(super) struct Contracts<'a, 'd> {
    pub definitions: &'d Definitions<'a>,
}

impl<'a> Contracts<'a, '_> {
    pub fn function(&self, module: usize, node: &StmtFunctionDef) -> Callee {
        Callee {
            name: node.name.to_string(),
            contract: self.signature(module, node),
            class: false,
        }
    }

    pub fn class(&self, module: usize, node: &'a StmtClassDef) -> Callee {
        Callee {
            name: node.name.to_string(),
            contract: self
                .constructor(module, node, 0)
                .unwrap_or(Contract::Unknown),
            class: true,
        }
    }

    pub fn method(&self, module: usize, class: &'a StmtClassDef, name: &str) -> Option<Callee> {
        let (owner, node) = self.find_method(module, class, name)?;
        Some(self.function(owner, node))
    }

    /// The only implementation of a method, in the class or the project classes it derives from.
    pub fn find_method(
        &self,
        module: usize,
        class: &'a StmtClassDef,
        name: &str,
    ) -> Option<(usize, &'a StmtFunctionDef)> {
        self.inherited_method(module, class, name, 0)
    }

    /// Whether the annotation of a ** parameter names the keywords or takes them from a
    /// `ParamSpec`.
    pub fn names_keywords(&self, module: usize, parameter: &Parameter) -> bool {
        match parameter.annotation.as_deref() {
            Some(Expr::Attribute(node)) => node.attr.as_str() == "kwargs",
            Some(annotation) => self.definitions.is_one_of(module, annotation, &UNPACKS),
            None => false,
        }
    }

    pub fn is_typed_dict(&self, module: usize, class: &StmtClassDef) -> bool {
        self.derives_typed_dict(module, class, 0)
    }

    fn derives_typed_dict(&self, module: usize, class: &StmtClassDef, depth: usize) -> bool {
        depth <= MAX_HOPS
            && class.bases().iter().any(|base| {
                let Some(name) = self.definitions.qualified(module, base) else {
                    return false;
                };
                TYPED_DICTS.contains(&name.as_str())
                    || self.definitions.get(&name).is_some_and(|located| {
                        matches!(located.definition, Definition::Class(node)
                            if self.derives_typed_dict(located.module, node, depth + 1))
                    })
            })
    }

    fn inherited_method(
        &self,
        module: usize,
        class: &'a StmtClassDef,
        name: &str,
        depth: usize,
    ) -> Option<(usize, &'a StmtFunctionDef)> {
        if depth > MAX_HOPS {
            return None;
        }
        match self.own_methods(module, class, &[name]).as_slice() {
            [] => {}
            [node] => return Some((module, node)),
            _ => return None,
        }
        for base in class.bases() {
            let qualified = self.definitions.qualified(module, base)?;
            if NEUTRAL_BASES.contains(&qualified.as_str()) {
                continue;
            }
            // A base outside the project could define the method first.
            let located = self.definitions.get(&qualified)?;
            let Definition::Class(node) = located.definition else {
                return None;
            };
            let found = self.inherited_method(located.module, node, name, depth + 1);
            if found.is_some() {
                return found;
            }
        }
        None
    }

    /// The definitions of `names` in a class body, without their overloads.
    fn own_methods(
        &self,
        module: usize,
        class: &'a StmtClassDef,
        names: &[&str],
    ) -> Vec<&'a StmtFunctionDef> {
        class
            .body
            .iter()
            .filter_map(Stmt::as_function_def_stmt)
            .filter(|node| {
                names.contains(&node.name.as_str())
                    && !node.decorator_list.iter().any(|item| {
                        self.definitions
                            .is_one_of(module, &item.expression, &OVERLOADS)
                    })
            })
            .collect()
    }

    fn signature(&self, module: usize, node: &StmtFunctionDef) -> Contract {
        let transparent = node.decorator_list.iter().all(|item| {
            self.definitions
                .is_one_of(module, &item.expression, &TRANSPARENT)
        });
        if !transparent {
            return Contract::Unknown;
        }
        match &node.parameters.kwarg {
            Some(parameter) if !self.names_keywords(module, parameter) => Contract::Open,
            _ => Contract::Declared { model: false },
        }
    }

    /// The contract of a class's constructor, or `None` where no class declares one.
    fn constructor(
        &self,
        module: usize,
        class: &'a StmtClassDef,
        depth: usize,
    ) -> Option<Contract> {
        if depth > MAX_HOPS || self.has_metaclass(module, class) {
            return Some(Contract::Unknown);
        }
        match self
            .own_methods(module, class, &["__init__", "__new__"])
            .as_slice()
        {
            [] => {}
            [node] => return Some(self.signature(module, node)),
            _ => return Some(Contract::Unknown),
        }
        let mut record = false;
        for item in &class.decorator_list {
            let is_one_of =
                |names: &[&str]| self.definitions.is_one_of(module, &item.expression, names);
            if is_one_of(&RECORD_DECORATORS) {
                record = true;
            } else if !is_one_of(&TRANSPARENT) {
                return Some(Contract::Unknown);
            }
        }
        if record {
            return Some(Contract::Declared { model: false });
        }
        let inherited = class
            .bases()
            .iter()
            .find_map(|base| self.base_constructor(module, base, depth))?;
        Some(match (inherited, extra_fields(class)) {
            (_, Extra::Allowed) => Contract::Open,
            (Contract::Unknown, _) | (_, Extra::Unknown) => Contract::Unknown,
            (contract, Extra::Unset) => contract,
            (_, Extra::Refused) => Contract::Declared { model: true },
        })
    }

    fn base_constructor(&self, module: usize, base: &Expr, depth: usize) -> Option<Contract> {
        let Some(qualified) = self.definitions.qualified(module, base) else {
            return Some(Contract::Unknown);
        };
        let name = qualified.as_str();
        if NEUTRAL_BASES.contains(&name) {
            return None;
        }
        if MODELS.contains(&name) || RECORDS.contains(&name) {
            return Some(Contract::Declared {
                model: MODELS.contains(&name),
            });
        }
        match self.definitions.get(name) {
            Some(located) if let Definition::Class(node) = located.definition => {
                self.constructor(located.module, node, depth + 1)
            }
            _ => Some(Contract::Unknown),
        }
    }

    /// Whether a metaclass can replace the constructor.
    fn has_metaclass(&self, module: usize, class: &StmtClassDef) -> bool {
        named(class.keywords(), "metaclass").is_some_and(|keyword| {
            !self
                .definitions
                .is_one_of(module, &keyword.value, &["abc.ABCMeta"])
        })
    }
}

/// Whether a Pydantic model accepts fields it does not declare.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Extra {
    Unset,
    Allowed,
    Refused,
    /// The configuration is computed elsewhere.
    Unknown,
}

fn extra_fields(class: &StmtClassDef) -> Extra {
    if let Some(keyword) = named(class.keywords(), "extra") {
        return extra_value(&keyword.value);
    }
    let is_config = |target: &Expr| {
        target
            .as_name_expr()
            .is_some_and(|name| name.id == "model_config")
    };
    let config = class.body.iter().find_map(|statement| match statement {
        Stmt::Assign(node) if node.targets.iter().any(is_config) => Some(node.value.as_ref()),
        Stmt::AnnAssign(node) if is_config(&node.target) => node.value.as_deref(),
        _ => None,
    });
    match config {
        None => Extra::Unset,
        Some(Expr::Call(call)) if call.arguments.keywords.iter().all(|kw| kw.arg.is_some()) => {
            named(&call.arguments.keywords, "extra")
                .map_or(Extra::Unset, |keyword| extra_value(&keyword.value))
        }
        Some(Expr::Dict(dict)) if dict.items.iter().all(|item| item.key.is_some()) => dict
            .items
            .iter()
            .find(|item| {
                matches!(&item.key, Some(Expr::StringLiteral(key)) if key.value.to_str() == "extra")
            })
            .map_or(Extra::Unset, |item| extra_value(&item.value)),
        Some(_) => Extra::Unknown,
    }
}

fn extra_value(value: &Expr) -> Extra {
    match value {
        Expr::StringLiteral(text) if text.value.to_str() == "allow" => Extra::Allowed,
        Expr::StringLiteral(_) => Extra::Refused,
        Expr::Attribute(node) if node.attr.as_str() == "allow" => Extra::Allowed,
        _ => Extra::Unknown,
    }
}

fn named<'k>(keywords: &'k [Keyword], name: &str) -> Option<&'k Keyword> {
    keywords.iter().find(|keyword| {
        keyword
            .arg
            .as_ref()
            .is_some_and(|argument| argument.as_str() == name)
    })
}
