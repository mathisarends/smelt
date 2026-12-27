//! Static outcome evidence in checked, inline Python subprocesses.
use super::TestFunction;
use crate::checker::analysis::walk::TreeNode;
use ruff_python_ast::{Expr, ExprCall, Stmt};
use ruff_python_parser::parse_module;

const CHECKED: [&str; 3] = [
    "subprocess.run",
    "subprocess.check_call",
    "subprocess.check_output",
];
const FLAGS: [&str; 5] = ["-P", "-I", "-E", "-B", "-u"];
const COMMAND_PARTS: usize = 3;
const SCRIPT_ARGUMENTS: usize = 2;

pub fn checked_python_assertions(
    call: &ExprCall,
    qualified: &str,
    resolve: &dyn Fn(&Expr) -> Option<String>,
    text: &dyn Fn(&Expr) -> Option<String>,
) -> bool {
    if !checked_options(call, qualified) {
        return false;
    }
    let command = call.arguments.args.first().or_else(|| {
        call.arguments
            .keywords
            .iter()
            .find(|keyword| {
                keyword
                    .arg
                    .as_ref()
                    .is_some_and(|arg| arg.as_str() == "args")
            })
            .map(|keyword| &keyword.value)
    });
    let Some((source, ignores_env)) =
        command.and_then(|command| python_source(command, resolve, text))
    else {
        return false;
    };
    if source.contains('\0') || (!ignores_env && !assertions_enabled(call, text)) {
        return false;
    }
    let Ok(parsed) = parse_module(&source) else {
        return false;
    };
    parsed.syntax().body.iter().any(|statement| {
        matches!(statement, Stmt::Assert(item)
            if !matches!(item.test.as_ref(), Expr::BooleanLiteral(value) if value.value))
    })
}

pub fn child_status_propagates<'a>(call: &'a Expr, function: &TestFunction<'a>) -> bool {
    let mut node = TreeNode::Expression(call);
    while let Some(parent) = function.parent(node) {
        if matches!(parent, TreeNode::Statement(Stmt::Try(_) | Stmt::With(_))) {
            return false;
        }
        node = parent;
    }
    true
}

fn option<'a>(call: &'a ExprCall, name: &str) -> Option<&'a Expr> {
    // A repeated keyword parses; the last one wins like in a dict.
    call.arguments
        .keywords
        .iter()
        .rev()
        .find(|keyword| keyword.arg.as_ref().is_some_and(|arg| arg.as_str() == name))
        .map(|keyword| &keyword.value)
}

fn checked_options(call: &ExprCall, qualified: &str) -> bool {
    if !CHECKED.contains(&qualified)
        || call
            .arguments
            .keywords
            .iter()
            .any(|keyword| keyword.arg.is_none())
    {
        return false;
    }
    if qualified == "subprocess.run"
        && !matches!(option(call, "check"), Some(Expr::BooleanLiteral(value)) if value.value)
    {
        return false;
    }
    if option(call, "executable").is_some() {
        return false;
    }
    if option(call, "shell")
        .is_some_and(|shell| !matches!(shell, Expr::BooleanLiteral(value) if !value.value))
    {
        return false;
    }
    true
}

fn assertions_enabled(call: &ExprCall, text: &dyn Fn(&Expr) -> Option<String>) -> bool {
    match option(call, "env") {
        None => true,
        Some(Expr::Dict(environment)) => environment.items.iter().all(|item| {
            let Some(name) = item.key.as_ref().and_then(text) else {
                // A dynamic key or dictionary expansion may set PYTHONOPTIMIZE.
                return false;
            };
            !name.eq_ignore_ascii_case("PYTHONOPTIMIZE")
                || matches!(text(&item.value).as_deref(), Some("" | "0"))
        }),
        Some(_) => false,
    }
}

fn python_source(
    command: &Expr,
    resolve: &dyn Fn(&Expr) -> Option<String>,
    text: &dyn Fn(&Expr) -> Option<String>,
) -> Option<(String, bool)> {
    let elements = match command {
        Expr::List(item) => &item.elts,
        Expr::Tuple(item) => &item.elts,
        _ => return None,
    };
    if elements.len() < COMMAND_PARTS {
        return None;
    }
    if resolve(&elements[0]).as_deref() != Some("sys.executable") {
        return None;
    }
    let mut arguments = &elements[1..];
    let mut ignores_env = false;
    while let Some(flag) = arguments.first().and_then(text) {
        if !FLAGS.contains(&flag.as_str()) {
            break;
        }
        ignores_env |= matches!(flag.as_str(), "-I" | "-E");
        arguments = &arguments[1..];
    }
    // Everything after the script goes to sys.argv, even strings like "-O".
    if arguments.len() < SCRIPT_ARGUMENTS || text(&arguments[0]).as_deref() != Some("-c") {
        return None;
    }
    Some((text(&arguments[1])?, ignores_env))
}
