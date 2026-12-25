//! Statically visible project context managers that propagate assertion failures.
use crate::checker::analysis::bindings::{
    BindingCounts, Coverage, qualified_name, unshadowed_bindings,
};
use crate::checker::analysis::walk::{TreeNode, nodes_below};
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Expr, Stmt, StmtClassDef, StmtFunctionDef};
use std::collections::HashSet;

#[derive(Default)]
pub(super) struct Contexts {
    sync: HashSet<String>,
    asynchronous: HashSet<String>,
}

impl Contexts {
    pub fn recognizes(&self, name: &str, asynchronous: bool) -> bool {
        if asynchronous {
            self.asynchronous.contains(name)
        } else {
            self.sync.contains(name)
        }
    }

    pub fn collect(&mut self, parsed: &ParsedSource, module: &str) {
        let text = &parsed.text.text;
        if !text.contains("__exit__") && !text.contains("__aexit__") && !text.contains("contextlib")
        {
            return;
        }
        let tree = parsed.module();
        let counts = BindingCounts::new(tree, Coverage::Full);
        if counts.get("*") > 0 {
            return;
        }
        let bindings = unshadowed_bindings(text, tree, &[]);
        for stmt in &tree.body {
            match stmt {
                Stmt::ClassDef(class)
                    if class.decorator_list.is_empty()
                        && counts.get(class.name.as_str()) == 1
                        && class.keywords().is_empty() =>
                {
                    let name = format!("{module}.{}", class.name);
                    if propagating_exit(class, "__exit__", false) {
                        self.sync.insert(name.clone());
                    }
                    if propagating_exit(class, "__aexit__", true) {
                        self.asynchronous.insert(name);
                    }
                }
                Stmt::FunctionDef(function) if counts.get(function.name.as_str()) == 1 => {
                    let [decorator] = function.decorator_list.as_slice() else {
                        continue;
                    };
                    let kind = qualified_name(&decorator.expression, &bindings);
                    let target = match (function.is_async, kind.as_deref()) {
                        (true, Some("contextlib.asynccontextmanager")) => &mut self.asynchronous,
                        (false, Some("contextlib.contextmanager")) => &mut self.sync,
                        _ => continue,
                    };
                    if propagating_generator(function) {
                        target.insert(format!("{module}.{}", function.name));
                    }
                }
                _ => {}
            }
        }
    }
}

/// A return annotation alone cannot rule out a truthy return.
fn propagating_exit(class: &StmtClassDef, name: &str, asynchronous: bool) -> bool {
    let Some(method) = class
        .body
        .iter()
        .filter_map(Stmt::as_function_def_stmt)
        .find(|method| method.name.as_str() == name)
    else {
        return false;
    };
    if method.is_async != asynchronous
        || !method.decorator_list.is_empty()
        || BindingCounts::of_class(class).get(name) != 1
    {
        return false;
    }
    method.body.iter().flat_map(|node| nodes_below(TreeNode::Statement(node))).all(|node| match node {
        TreeNode::Statement(Stmt::Return(ret)) => matches!(ret.value.as_deref(), None | Some(Expr::NoneLiteral(_))) || matches!(ret.value.as_deref(), Some(Expr::BooleanLiteral(value)) if !value.value),
        TreeNode::Expression(Expr::Yield(_) | Expr::YieldFrom(_)) => false,
        _ => true,
    })
}

/// A direct yield or try/finally around one yield is enough. An exception handler,
/// another context or a control transfer during cleanup could swallow the exception.
fn propagating_generator(function: &StmtFunctionDef) -> bool {
    let mut yields = 0;
    for node in function
        .body
        .iter()
        .flat_map(|stmt| nodes_below(TreeNode::Statement(stmt)))
    {
        match node {
            TreeNode::Expression(Expr::Yield(_)) => yields += 1,
            TreeNode::Statement(Stmt::Try(item)) if !item.handlers.is_empty() => return false,
            TreeNode::Statement(
                Stmt::With(_)
                | Stmt::Return(_)
                | Stmt::Break(_)
                | Stmt::Continue(_)
                | Stmt::FunctionDef(_)
                | Stmt::ClassDef(_),
            )
            | TreeNode::Expression(Expr::YieldFrom(_) | Expr::Lambda(_)) => return false,
            _ => {}
        }
    }
    yields == 1
}
