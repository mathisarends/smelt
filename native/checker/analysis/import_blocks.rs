//! Where a new import statement keeps the order that Ruff's `I001` checks by default.
use super::edits::{guarded_imports, is_docstring, python_strip};
use super::stdlib::is_stdlib;
use crate::checker::source::ParsedSource;
use ruff_python_ast::Stmt;
use ruff_text_size::Ranged;
use std::cmp::Reverse;

/// The place of a statement in the default order. Ruff separates sections with a blank
/// line and puts `import x` before `from x import y` in each of them.
#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct Order {
    section: Section,
    from: bool,
    parents: Reverse<u32>,
    lowercase: String,
    module: String,
}

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Section {
    Future,
    Standard,
    /// Third-party and first-party modules, which only the configuration of Ruff tells apart.
    Installed,
    Relative,
}

impl Order {
    fn new(module: &str, from: bool, parents: u32) -> Self {
        let section = match module {
            _ if parents > 0 => Section::Relative,
            "__future__" => Section::Future,
            module if is_stdlib(module) => Section::Standard,
            _ => Section::Installed,
        };
        Self {
            section,
            from,
            parents: Reverse(parents),
            lowercase: module.to_lowercase(),
            module: module.to_owned(),
        }
    }

    /// The order of one import; Ruff splits a statement that imports several modules.
    fn of(statement: &Stmt) -> Option<Self> {
        match statement {
            Stmt::Import(node) => match node.names.as_slice() {
                [only] => Some(Self::new(&only.name, false, 0)),
                _ => None,
            },
            Stmt::ImportFrom(node) => {
                let module = node.module.as_ref().map_or("", |module| module.as_str());
                Some(Self::new(module, true, node.level))
            }
            _ => None,
        }
    }
}

/// Where whole import lines go, and the blank lines that separate their section.
pub struct Place {
    pub offset: usize,
    pub blank_before: bool,
    pub blank_after: bool,
}

/// The place of `import module` or `from module import ...` in the first import block.
///
/// None when the block has another order, so a fix does not mix two orders, and when
/// the section of `module` depends on the configuration of Ruff.
pub fn sorted_place(parsed: &ParsedSource, module: &str, from: bool) -> Option<Place> {
    let new = Order::new(module, from, 0);
    if new.section == Section::Installed {
        return None;
    }
    let text = &parsed.text;
    let body = &parsed.module().body;
    let first = body
        .iter()
        .position(|item| matches!(item, Stmt::Import(_) | Stmt::ImportFrom(_)))?;
    let precedes = |(index, item): (usize, &Stmt)| {
        // A future import cannot follow other code, not even guarded imports.
        (index == 0 && is_docstring(item))
            || (new.section != Section::Future && guarded_imports(item))
    };
    if !body[..first].iter().enumerate().all(precedes) {
        return None;
    }
    let block: Vec<&Stmt> = body[first..]
        .iter()
        .take_while(|item| matches!(item, Stmt::Import(_) | Stmt::ImportFrom(_)))
        .collect();
    let orders: Vec<Order> = block
        .iter()
        .map(|item| Order::of(item))
        .collect::<Option<_>>()?;
    if !is_sorted(parsed, &block, &orders) {
        return None;
    }
    let index = orders.partition_point(|order| *order <= new);
    let previous = index
        .checked_sub(1)
        .map(|index| (block[index], &orders[index]));
    let after = |statement: &Stmt| text.line_end_at(usize::from(statement.end()));
    let before = |statement: &Stmt| text.line_start(text.line_at(usize::from(statement.start())));
    let next = block.get(index).zip(orders.get(index));
    Some(match (previous, next) {
        // Comments above an import belong to it, but above the block to the file.
        (_, Some((next, order)))
            if order.section == new.section
                && (previous.is_none() || !is_commented(parsed, next)) =>
        {
            Place {
                offset: before(next),
                blank_before: false,
                blank_after: false,
            }
        }
        // The blank line after the previous import now follows the new one.
        (Some((previous, order)), _) => Place {
            offset: after(previous),
            blank_before: order.section != new.section,
            blank_after: false,
        },
        (None, next) => Place {
            offset: before(next?.0),
            blank_before: false,
            blank_after: true,
        },
    })
}

/// Whether the block has the default order, as far as the source shows it.
fn is_sorted(parsed: &ParsedSource, block: &[&Stmt], orders: &[Order]) -> bool {
    let text = &parsed.text;
    let (Some(first), Some(last)) = (block.first(), block.last()) else {
        return false;
    };
    let start = text.line_start(text.line_at(usize::from(first.start())));
    let end = text.line_end_at(usize::from(last.end()));
    // Comments such as `isort: split` give a part of the block an order of its own.
    if text.text[start..end].contains("isort:") {
        return false;
    }
    block
        .windows(2)
        .zip(orders.windows(2))
        .all(|(pair, order)| {
            let above = text.line_at(usize::from(pair[0].end()));
            let below = text.line_at(usize::from(pair[1].start()));
            let separated = (above + 1..below).any(|line| python_strip(text.line(line)).is_empty());
            let [left, right] = order else { return false };
            // Ruff also leaves a blank line above a comment inside a section.
            let commented = is_commented(parsed, pair[1]);
            if separated {
                left.section < right.section
                    || (left.section, right.section) == (Section::Installed, Section::Installed)
                    || (commented && left <= right)
            } else {
                above < below && !commented && left.section == right.section && left <= right
            }
        })
}

/// Whether a comment stands directly above the statement.
fn is_commented(parsed: &ParsedSource, statement: &Stmt) -> bool {
    let text = &parsed.text;
    let start = usize::from(statement.start());
    text.block_start(start) < text.line_start(text.line_at(start))
}
