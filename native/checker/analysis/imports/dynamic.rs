//! Recognize calls to the import machinery without evaluating their arguments.
use crate::checker::analysis::bindings::{BindingCounts, Coverage, Names, qualified_name};
use crate::checker::files::is_identifier;
use crate::checker::source::ParsedSource;
use ruff_python_ast::visitor::{self, Visitor};
use ruff_python_ast::{Expr, ExprCall, Stmt};

pub(super) struct Load<'a> {
    pub call: &'a ExprCall,
    pub loader: &'static str,
    pub target: Option<&'a str>,
}

pub(super) fn loads(parsed: &ParsedSource) -> Vec<Load<'_>> {
    let source = &parsed.text.text;
    if !source.contains("importlib") && !source.contains("__import__") {
        return Vec::new();
    }
    let counts = BindingCounts::new(parsed.module(), Coverage::Full);
    if counts.get("*") > 0 {
        return Vec::new();
    }
    let mut names = Names::new();
    if counts.get("__import__") == 0 {
        names.insert("__import__", "builtins.__import__".to_owned());
    }
    let mut visitor = LoadVisitor {
        counts,
        names,
        found: Vec::new(),
    };
    visitor.visit_body(&parsed.module().body);
    visitor.found
}

struct LoadVisitor<'a> {
    counts: BindingCounts<'a>,
    names: Names<'a>,
    found: Vec<Load<'a>>,
}

impl<'a> Visitor<'a> for LoadVisitor<'a> {
    fn visit_body(&mut self, body: &'a [Stmt]) {
        // Only a preceding, unique binding in this suite or an enclosing one
        // is evidence. Never leak a local or conditional import into a sibling.
        let mut added = Vec::new();
        for statement in body {
            let (aliases, target, binding) = match statement {
                Stmt::Import(item) => (&item.names, "importlib", "importlib"),
                Stmt::ImportFrom(item)
                    if item.level == 0
                        && item
                            .module
                            .as_ref()
                            .is_some_and(|name| name.as_str() == "importlib") =>
                {
                    (&item.names, "import_module", "importlib.import_module")
                }
                _ => {
                    self.visit_stmt(statement);
                    continue;
                }
            };
            for alias in aliases {
                let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                if alias.name.as_str() == target && self.counts.get(local) == 1 {
                    self.names.insert(local, binding.to_owned());
                    added.push(local);
                }
            }
        }
        for local in added {
            self.names.remove(local);
        }
    }

    fn visit_expr(&mut self, expression: &'a Expr) {
        if let Expr::Call(call) = expression {
            let loader = match qualified_name(&call.func, &self.names).as_deref() {
                Some("importlib.import_module") => Some("importlib.import_module"),
                Some("builtins.__import__") => Some("__import__"),
                _ => None,
            };
            if let Some(loader) = loader {
                let target = match (&*call.arguments.args, &*call.arguments.keywords) {
                    ([Expr::StringLiteral(name)], []) => Some(name.value.to_str()),
                    ([], [kw]) if kw.arg.as_ref().is_some_and(|name| name.as_str() == "name") => kw
                        .value
                        .as_string_literal_expr()
                        .map(|name| name.value.to_str()),
                    _ => None,
                };
                self.found.push(Load {
                    call,
                    loader,
                    target: target.filter(|name| name.split('.').all(is_identifier)),
                });
            }
        }
        visitor::walk_expr(self, expression);
    }
}
