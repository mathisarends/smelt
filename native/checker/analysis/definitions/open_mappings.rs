//! An open mapping belongs to one explicit alias, identified by its defining expression.
use super::{Definition, Definitions, definition, parse_eval};
use crate::checker::analysis::comments::{Comments, is_reason, open_mapping_reason};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use ruff_python_ast::Stmt;
use ruff_text_size::{Ranged, TextSize};
use std::collections::{HashMap, HashSet};

#[derive(Default)]
pub struct Declarations {
    aliases: HashSet<(usize, TextSize)>,
    pub issues: Vec<Issue>,
}

pub struct Issue {
    pub module: usize,
    pub offset: usize,
    pub problem: Problem,
}

pub enum Problem {
    MissingAlias,
    MissingReason,
    Redundant,
}

impl Declarations {
    pub(super) fn contains(&self, module: usize, start: TextSize) -> bool {
        self.aliases.contains(&(module, start))
    }

    pub(super) fn read(
        definitions: &Definitions<'_>,
        sources: &[(&SourceFile, &ParsedSource)],
    ) -> Self {
        let mut declarations = Self::default();
        for (module, (file, parsed)) in sources.iter().enumerate() {
            if !parsed.text.text.contains("open-mapping") {
                continue;
            }
            let comments = Comments::scan(parsed);
            let aliases: HashMap<_, _> = parsed
                .module()
                .body
                .iter()
                .filter_map(|statement| {
                    if !matches!(statement, Stmt::TypeAlias(_) | Stmt::AnnAssign(_)) {
                        return None;
                    }
                    let (name, Definition::Value(value)) =
                        definition(statement, &definitions.modules[module])?
                    else {
                        return None;
                    };
                    let canonical = format!("{}.{name}", file.module);
                    definitions.get(&canonical)?;
                    let (line, column) = parsed.text.position(usize::from(statement.start()));
                    (column == 0).then_some((line, value))
                })
                .collect();
            for (line, offset, text) in comments.ordered() {
                let Some(reason) = open_mapping_reason(text) else {
                    continue;
                };
                let issue = |problem| Issue {
                    module,
                    offset,
                    problem,
                };
                let Some(&value) = aliases
                    .get(&(line + 1))
                    .filter(|_| comments.is_standalone(line))
                else {
                    declarations.issues.push(issue(Problem::MissingAlias));
                    continue;
                };
                if !is_reason(reason) {
                    declarations.issues.push(issue(Problem::MissingReason));
                    continue;
                }
                let quoted = value
                    .as_string_literal_expr()
                    .and_then(|text| parse_eval(text.value.to_str()));
                let annotation = quoted.as_ref().map_or(value, |parsed| parsed.expr());
                if definitions.mapping_value(module, annotation).is_none() {
                    declarations.issues.push(issue(Problem::Redundant));
                    continue;
                }
                declarations.aliases.insert((module, value.start()));
            }
        }
        declarations
    }
}
