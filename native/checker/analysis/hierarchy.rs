//! The project classes that inherit from each class.
use super::definitions::{Definition, Definitions};
use crate::checker::files::SourceFile;
use crate::checker::source::ParsedSource;
use ruff_python_ast::{Stmt, StmtClassDef};
use std::collections::{HashMap, HashSet};

/// A top-level class whose name is bound once.
pub struct Subclass<'a> {
    /// The canonical name, such as `app.remote.Remote`.
    pub name: String,
    /// The number of its module in the analyzed sources.
    pub module: usize,
    pub node: &'a StmtClassDef,
}

pub struct Hierarchy<'a> {
    /// Canonical name of a class to the classes that name it as a base.
    children: HashMap<String, Vec<Subclass<'a>>>,
}

impl<'a> Hierarchy<'a> {
    /// `definitions` must number the modules in the order of `sources`.
    pub fn new(
        sources: &[(&'a SourceFile, &'a ParsedSource)],
        definitions: &Definitions<'a>,
    ) -> Self {
        let mut children: HashMap<String, Vec<Subclass<'a>>> = HashMap::new();
        for (module, (file, parsed)) in sources.iter().enumerate() {
            for node in parsed
                .module()
                .body
                .iter()
                .filter_map(Stmt::as_class_def_stmt)
            {
                let name = format!("{}.{}", file.module, node.name);
                let unique = definitions
                    .get(&name)
                    .is_some_and(|found| matches!(found.definition, Definition::Class(_)));
                if !unique {
                    continue;
                }
                for base in node.bases() {
                    if let Some(base) = definitions.qualified(module, base) {
                        children.entry(base).or_default().push(Subclass {
                            name: name.clone(),
                            module,
                            node,
                        });
                    }
                }
            }
        }
        Self { children }
    }

    /// Every class below `class`, each once.
    pub fn descendants(&self, class: &str) -> Vec<&Subclass<'a>> {
        let mut seen = HashSet::from([class]);
        let mut found = Vec::new();
        let mut pending = vec![class];
        while let Some(parent) = pending.pop() {
            for child in self.children.get(parent).into_iter().flatten() {
                if seen.insert(&child.name) {
                    found.push(child);
                    pending.push(&child.name);
                }
            }
        }
        found
    }
}
