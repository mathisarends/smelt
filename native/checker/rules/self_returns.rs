//! typing/prefer-self-return: methods that return their own class by name instead of `Self`.
use super::structure::{StructureContext, StructureFinding};
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, Names, dotted_name, qualified_name, typing_bindings, typing_name,
    unshadowed_bindings,
};
use crate::checker::analysis::definitions::Definitions;
use crate::checker::analysis::edits::{add_from_import, fix};
use crate::checker::analysis::hierarchy::{Hierarchy, Subclass};
use crate::checker::analysis::nodes::{parse_eval, subscript_parts};
use crate::checker::analysis::python_target::{PythonTarget, PythonTargets};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use rayon::prelude::*;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Operator, Stmt, StmtClassDef, StmtFunctionDef};
use ruff_text_size::{Ranged, TextRange};
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

const SELF_IN_TYPING: (u64, u64) = (3, 11);
/// A metaclass creates classes, and type checkers refuse `Self` in one.
const METACLASSES: [&str; 4] = [
    "builtins.type",
    "abc.ABCMeta",
    "enum.EnumMeta",
    "enum.EnumType",
];
/// Ruff's PYI034 reports these methods.
const COVERED_BY_RUFF: [&str; 16] = [
    "__new__",
    "__enter__",
    "__aenter__",
    "__iadd__",
    "__isub__",
    "__imul__",
    "__imatmul__",
    "__itruediv__",
    "__ifloordiv__",
    "__imod__",
    "__ipow__",
    "__ilshift__",
    "__irshift__",
    "__iand__",
    "__ixor__",
    "__ior__",
];

pub(super) fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    let modules: Vec<Reported<'_>> = context
        .sources
        .par_iter()
        .filter_map(|(source, parsed)| reported(source, parsed, context.targets))
        .collect();
    if modules.is_empty() {
        return Vec::new();
    }
    let definitions = context.definitions();
    let hierarchy = Hierarchy::new(context.sources, definitions);
    modules
        .iter()
        .flat_map(|module| module.methods.iter().map(move |method| (module, method)))
        .map(|(module, method)| {
            let overrides = conflicting_overrides(module, method, &hierarchy, definitions);
            finding(module, method, &overrides, context.targets)
        })
        .collect()
}

/// The methods of one module that the rule reports.
struct Reported<'a> {
    source: &'a SourceFile,
    parsed: &'a ParsedSource,
    methods: Vec<Method<'a>>,
    import: Option<SelfImport>,
}

fn reported<'a>(
    source: &'a SourceFile,
    parsed: &'a ParsedSource,
    targets: &PythonTargets,
) -> Option<Reported<'a>> {
    let module = parsed.module();
    let mut methods = Methods {
        names: unshadowed_bindings(
            &parsed.text.text,
            module,
            &["classmethod", "staticmethod", "type"],
        ),
        typing: typing_bindings(module),
        bound: BindingCounts::new(module, Coverage::Full),
        path: Vec::new(),
        found: Vec::new(),
    };
    methods.visit_body(&module.body);
    let Methods {
        typing,
        bound,
        found,
        ..
    } = methods;
    (!found.is_empty()).then(|| Reported {
        source,
        parsed,
        methods: found,
        import: self_import(parsed, &targets.for_path(&source.absolute), &typing, &bound),
    })
}

/// An override whose annotation no longer fits when the overridden method returns `Self`.
struct Override {
    /// The class and method, such as `Remote.for_user`.
    method: String,
    module: String,
    class: String,
}

/// With `Self`, an override has to return its own class or one below it. An annotation
/// that names another class of the same family was valid only before.
fn conflicting_overrides(
    module: &Reported<'_>,
    method: &Method<'_>,
    hierarchy: &Hierarchy<'_>,
    definitions: &Definitions<'_>,
) -> Vec<Override> {
    let class = format!("{}.{}", module.source.module, method.class);
    let below = hierarchy.descendants(&class);
    let names = |classes: &[&Subclass<'_>]| -> HashSet<String> {
        classes.iter().map(|item| item.name.clone()).collect()
    };
    let mut family = names(&below);
    family.insert(class);
    let mut found: Vec<Override> = below
        .iter()
        .filter(|child| {
            let named: Vec<String> = child
                .node
                .body
                .iter()
                .filter_map(Stmt::as_function_def_stmt)
                .filter(|node| node.name.as_str() == method.name)
                .filter_map(|node| node.returns.as_deref())
                .flat_map(|annotation| definitions.named_types(child.module, annotation))
                .filter(|name| family.contains(name) && *name != child.name)
                .collect();
            if named.is_empty() {
                return false;
            }
            let allowed = names(&hierarchy.descendants(&child.name));
            named.iter().any(|name| !allowed.contains(name))
        })
        .filter_map(|child| {
            let (module, class) = child.name.rsplit_once('.')?;
            Some(Override {
                method: format!("{class}.{}", method.name),
                module: module.to_owned(),
                class: class.to_owned(),
            })
        })
        .collect();
    found.sort_by(|left, right| (&left.module, &left.method).cmp(&(&right.module, &right.method)));
    found
}

/// A method whose return annotation can be `Self`.
struct Method<'a> {
    class: String,
    name: &'a str,
    /// What the method returns, such as `cls(...)`.
    returned: &'static str,
    named: Named,
}

/// Where an annotation names the class.
struct Named {
    range: TextRange,
    /// Whether the range is a quoted union with `None`, which the repair writes again.
    optional: bool,
}

struct Methods<'a> {
    names: HashMap<String, String>,
    typing: Names<'a>,
    bound: BindingCounts<'a>,
    /// The names that lead to the current class from its module or function.
    path: Vec<&'a str>,
    found: Vec<Method<'a>>,
}

impl<'a> Visitor<'a> for Methods<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::ClassDef(class) => {
                self.path.push(class.name.as_str());
                if self.is_eligible(class) {
                    for item in &class.body {
                        if let Stmt::FunctionDef(node) = item {
                            self.found.extend(self.method(class, item, node));
                        }
                    }
                }
                self.visit_body(&class.body);
                self.path.pop();
            }
            Stmt::FunctionDef(node) => {
                let outer = std::mem::take(&mut self.path);
                self.visit_body(&node.body);
                self.path = outer;
            }
            _ => visitor::walk_stmt(self, statement),
        }
    }

    fn visit_expr(&mut self, _expression: &'a Expr) {}
}

impl<'a> Methods<'a> {
    /// Whether the name of the class can only mean this class, and `Self` is allowed in it.
    fn is_eligible(&self, class: &StmtClassDef) -> bool {
        self.bound.get(self.path[0]) == 1
            && !class.bases().iter().any(|base| {
                qualified_name(base, &self.names)
                    .is_some_and(|name| METACLASSES.contains(&name.as_str()))
            })
    }

    fn method(
        &self,
        class: &StmtClassDef,
        statement: &'a Stmt,
        node: &'a StmtFunctionDef,
    ) -> Option<Method<'a>> {
        let name = node.name.as_str();
        let annotation = node.returns.as_deref()?;
        if COVERED_BY_RUFF.contains(&name) || self.is_decorated(node, "builtins.staticmethod") {
            return None;
        }
        let parameters = &node.parameters;
        let first = parameters.posonlyargs.first().or(parameters.args.first())?;
        // An annotated receiver has a type of its own, which excludes `Self`.
        if first.parameter.annotation.is_some() {
            return None;
        }
        let named = self.own_class(class, annotation, false)?;
        let receiver = first.parameter.name.as_str();
        let counts = BindingCounts::direct_of_statements([statement]);
        if counts.get(receiver) != 1 {
            return None;
        }
        let mut returns = Returns::default();
        returns.visit_body(&node.body);
        if returns.generator {
            return None;
        }
        let forms = Forms {
            receiver,
            classmethod: self.is_decorated(node, "builtins.classmethod"),
            has_type: self.names.contains_key("type"),
        };
        let mut returned = None;
        for value in returns.values {
            let form = match value {
                Expr::NoneLiteral(_) => continue,
                Expr::Name(local) if local.id.as_str() != receiver => {
                    let local = local.id.as_str();
                    let assigned = returns.assigned.get(local).copied()?;
                    // Another binding or a declared type can make it something else.
                    if counts.get(local) != 1 {
                        return None;
                    }
                    forms.created(assigned)?
                }
                value => forms.of(value)?,
            };
            returned.get_or_insert(form);
        }
        Some(Method {
            class: self.path.join("."),
            name,
            returned: returned?,
            named,
        })
    }

    fn is_decorated(&self, node: &StmtFunctionDef, name: &str) -> bool {
        node.decorator_list.iter().any(|decorator| {
            qualified_name(&decorator.expression, &self.names).as_deref() == Some(name)
        })
    }

    /// The one place where `annotation` names `class`, alone or in a union with `None`.
    fn own_class(&self, class: &StmtClassDef, annotation: &Expr, quoted: bool) -> Option<Named> {
        let in_union = |own: &Expr| {
            let named = self.own_class(class, own, quoted)?;
            Some(Named {
                optional: quoted,
                ..named
            })
        };
        match annotation {
            Expr::StringLiteral(text) => {
                let parsed = parse_eval(text.value.to_str())?;
                let inner = self.own_class(class, parsed.expr(), true)?;
                Some(Named {
                    range: text.range(),
                    ..inner
                })
            }
            Expr::BinOp(union) if union.op == Operator::BitOr => {
                match (union.left.as_ref(), union.right.as_ref()) {
                    (Expr::NoneLiteral(_), own) | (own, Expr::NoneLiteral(_)) => in_union(own),
                    _ => None,
                }
            }
            Expr::Subscript(item) if typing_name(&item.value, &self.typing) == Some("Optional") => {
                in_union(&item.slice)
            }
            Expr::Subscript(item) => {
                let own = type_parameters(class, &self.typing)?;
                let arguments: Vec<&str> = subscript_parts(&item.slice)
                    .iter()
                    .map(|part| part.as_name_expr().map(|name| name.id.as_str()))
                    .collect::<Option<_>>()?;
                // `Box[int]` in `Box[T]` is another type than `Self`.
                (arguments == own)
                    .then(|| self.own_name(&item.value, annotation))
                    .flatten()
            }
            other => self.own_name(other, other),
        }
    }

    fn own_name(&self, name: &Expr, whole: &Expr) -> Option<Named> {
        (dotted_name(name)? == self.path.join(".")).then(|| Named {
            range: whole.range(),
            optional: false,
        })
    }
}

/// The names of the type parameters a class declares itself.
fn type_parameters<'a>(class: &'a StmtClassDef, typing: &Names<'_>) -> Option<Vec<&'a str>> {
    if let Some(declared) = &class.type_params {
        return declared
            .iter()
            .map(|parameter| parameter.is_type_var().then_some(parameter.name().as_str()))
            .collect();
    }
    class.bases().iter().find_map(|base| {
        let Expr::Subscript(item) = base else {
            return None;
        };
        if !matches!(
            typing_name(&item.value, typing),
            Some("Generic" | "Protocol")
        ) {
            return None;
        }
        subscript_parts(&item.slice)
            .iter()
            .map(|part| part.as_name_expr().map(|name| name.id.as_str()))
            .collect()
    })
}

/// The expressions that have the type `Self` in one method.
struct Forms<'a> {
    receiver: &'a str,
    classmethod: bool,
    /// Whether `type` is the builtin.
    has_type: bool,
}

impl Forms<'_> {
    fn of(&self, value: &Expr) -> Option<&'static str> {
        if !self.classmethod && self.is_receiver(value) {
            return Some("self");
        }
        self.created(value)
    }

    /// A new instance of the class the method was called on.
    fn created(&self, value: &Expr) -> Option<&'static str> {
        let call = value.as_call_expr()?;
        if self.classmethod {
            return self.is_receiver(&call.func).then_some("cls(...)");
        }
        match call.func.as_ref() {
            Expr::Call(inner) if self.has_type && self.is_type_of_receiver(inner) => {
                Some("type(self)(...)")
            }
            Expr::Attribute(node)
                if node.attr.as_str() == "__class__" && self.is_receiver(&node.value) =>
            {
                Some("self.__class__(...)")
            }
            _ => None,
        }
    }

    fn is_type_of_receiver(&self, call: &ExprCall) -> bool {
        call.func
            .as_name_expr()
            .is_some_and(|name| name.id.as_str() == "type")
            && call.arguments.keywords.is_empty()
            && matches!(call.arguments.args.as_ref(), [only] if self.is_receiver(only))
    }

    fn is_receiver(&self, value: &Expr) -> bool {
        value
            .as_name_expr()
            .is_some_and(|name| name.id.as_str() == self.receiver)
    }
}

/// What a function returns and assigns, without its nested definitions.
#[derive(Default)]
struct Returns<'a> {
    values: Vec<&'a Expr>,
    /// The value of each plain assignment to one name.
    assigned: HashMap<&'a str, &'a Expr>,
    generator: bool,
}

impl<'a> Visitor<'a> for Returns<'a> {
    fn visit_stmt(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::FunctionDef(_) | Stmt::ClassDef(_) => return,
            Stmt::Return(node) => self.values.extend(node.value.as_deref()),
            Stmt::Assign(node) => {
                if let [Expr::Name(name)] = node.targets.as_slice() {
                    self.assigned.insert(name.id.as_str(), &node.value);
                }
            }
            _ => {}
        }
        visitor::walk_stmt(self, statement);
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Lambda(_) => return,
            Expr::Yield(_) | Expr::YieldFrom(_) => self.generator = true,
            _ => {}
        }
        visitor::walk_expr(self, expression);
    }
}

/// How this module spells `Self`, and the edit that imports it.
struct SelfImport {
    name: String,
    edit: Option<Value>,
}

fn self_import(
    parsed: &ParsedSource,
    target: &PythonTarget,
    typing: &Names<'_>,
    bound: &BindingCounts<'_>,
) -> Option<SelfImport> {
    let imported = typing
        .iter()
        .filter(|(_, target)| matches!(target.as_str(), "typing.Self" | "typing_extensions.Self"))
        .map(|(local, _)| (*local).to_owned())
        .min();
    if let Some(name) = imported {
        return Some(SelfImport { name, edit: None });
    }
    let available = target
        .minimum
        .is_some_and(|minimum| minimum >= SELF_IN_TYPING);
    (available && bound.get("Self") == 0 && bound.get("*") == 0).then(|| SelfImport {
        name: "Self".to_owned(),
        edit: Some(add_from_import(parsed, "typing", "Self")),
    })
}

fn finding(
    module: &Reported<'_>,
    method: &Method<'_>,
    overrides: &[Override],
    targets: &PythonTargets,
) -> StructureFinding {
    let Method {
        class,
        name,
        returned,
        named,
    } = method;
    let text = &module.parsed.text;
    // The rewrite would leave overrides behind that a type checker then refuses.
    let import = module.import.as_ref().filter(|_| overrides.is_empty());
    let repair = import.map(|import| {
        let union = if named.optional { " | None" } else { "" };
        let annotation = format!("{}{union}", import.name);
        let mut edits: Vec<Value> = import.edit.iter().cloned().collect();
        edits.push(text.replace(named.range, &annotation));
        fix(
            "unsafe",
            &format!("Annotate the result of {class}.{name} with Self"),
            edits,
        )
    });
    let below = targets
        .for_path(&module.source.absolute)
        .below(SELF_IN_TYPING.0, SELF_IN_TYPING.1);
    let source = if below { "typing_extensions" } else { "typing" };
    let mut hint = format!("Annotate the result with Self from {source}.");
    let mut expected = json!({
        "class": class,
        "method": name,
        "returned": returned,
        "automatic_rewrite": repair.is_some(),
    });
    if let [first, others @ ..] = overrides {
        let Override {
            method,
            module,
            class: own,
        } = first;
        let more = match others.len() {
            0 => String::new(),
            count => format!(" (and {count} more)"),
        };
        hint.push_str(&format!(
            " In the same change, annotate the override {method} in {module}{more} with \
             {own} or Self: it names another class, which does not fit Self."
        ));
        expected["overrides"] = overrides
            .iter()
            .map(|item| format!("{}.{}", item.module, item.method))
            .collect();
    }
    let (line, column) = text.position(usize::from(named.range.start()));
    StructureFinding {
        message: format!("{class}.{name} returns {returned} but is annotated with {class}"),
        path: module.source.path.clone(),
        source_module: Some(module.source.module.clone()),
        position: Some((line, column + 1)),
        expected,
        hint,
        fix: repair,
        ..StructureFinding::default()
    }
}
