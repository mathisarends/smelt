//! Project-owned Git ignores. Local excludes and global Git settings must not
//! change the inventory between a developer's checkout and CI.
use super::config::paths::posix;
use super::vfs;
use gix_ignore::{Search, glob::pattern::Case};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

#[derive(Default)]
pub struct GitFiles(Option<Worktree>);

struct Worktree {
    top: PathBuf,
    index: gix::index::File,
    directories: Mutex<HashMap<PathBuf, Arc<Directory>>>,
}

#[derive(Default)]
struct Directory {
    patterns: Search,
    ignored: Option<(PathBuf, usize)>,
    checkout: bool,
}

impl GitFiles {
    pub fn discover(root: &Path) -> Self {
        // A mounted index or revision contains tracked files only.
        if vfs::is_snapshot(root) {
            return Self::default();
        }
        let Ok(repo) = crate::git::open(root) else {
            return Self::default();
        };
        let Some(top) = repo.workdir() else {
            return Self::default();
        };
        let Ok(index) = gix::index::File::at_or_default(
            repo.git_dir().join("index"),
            repo.object_hash(),
            false,
            Default::default(),
        ) else {
            // Without a readable index, never discard potentially tracked files.
            return Self::default();
        };
        let Ok(top) = vfs::canonicalize(top) else {
            return Self::default();
        };
        Self(Some(Worktree {
            top,
            index,
            directories: Mutex::default(),
        }))
    }

    pub fn skips(&self, path: &Path, directory: bool) -> bool {
        let Some(tree) = &self.0 else {
            return false;
        };
        if !path.starts_with(&tree.top) || path == tree.top {
            return false;
        }
        if directory {
            let state = tree.directory(path);
            state.checkout || (state.ignored.is_some() && !tree.tracked(path))
        } else {
            let parent = tree.directory(path.parent().unwrap());
            parent.checkout
                || (tree.matching(&parent, path, false).is_some() && !tree.tracked(path))
        }
    }

    /// Only prove containment for a literal path or a whole subtree. An
    /// ignored directory covers every descendant, even before it exists.
    pub fn redundant(&self, root: &Path, pattern: &str) -> Option<(PathBuf, usize)> {
        let tree = self.0.as_ref()?;
        let normalized = pattern.trim_matches('/');
        let literal = normalized.strip_suffix("/**").unwrap_or(normalized);
        if literal.contains(['*', '?', '\\', ':'])
            || literal
                .split('/')
                .any(|part| matches!(part, "" | "." | ".."))
        {
            return None;
        }
        let path = root.join(literal);
        if tree.tracked(&path) {
            return None;
        }
        let subtree = normalized != literal;
        let directory = subtree || vfs::is_dir(&path);
        if let Some(source) = tree.matching(&tree.directory(path.parent()?), &path, directory) {
            return Some(source);
        }
        if subtree {
            return tree.ignored_contents(&path);
        }
        None
    }
}

impl Worktree {
    /// A trailing /* or /** ignores all children without ignoring the
    /// directory itself. A later negation could restore some of them.
    fn ignored_contents(&self, path: &Path) -> Option<(PathBuf, usize)> {
        let state = self.directory(path);
        for list in state.patterns.patterns.iter().rev() {
            let source = list.source.as_ref()?;
            let relative = posix(path.strip_prefix(source.parent()?).ok()?);
            for entry in list.patterns.iter().rev() {
                let glob = &entry.pattern;
                if glob.is_negative() {
                    return None;
                }
                if glob
                    .mode
                    .contains(gix_ignore::glob::pattern::Mode::MUST_BE_DIR)
                {
                    continue;
                }
                if let Some(pos) = glob.first_wildcard_pos
                    && glob.text[..pos].strip_suffix(b"/") == Some(relative.as_bytes())
                    && matches!(&glob.text[pos..], b"*" | b"**")
                {
                    return Some((source.clone(), entry.sequence_number));
                }
            }
        }
        None
    }

    fn tracked(&self, path: &Path) -> bool {
        let relative = posix(path.strip_prefix(&self.top).unwrap());
        self.index.entry_by_path(relative.as_str().into()).is_some()
            || self
                .index
                .prefixed_entries(format!("{relative}/").as_str().into())
                .is_some()
    }

    fn matching(
        &self,
        parent: &Directory,
        path: &Path,
        directory: bool,
    ) -> Option<(PathBuf, usize)> {
        // Git never re-includes files below an excluded parent. We still
        // traverse such a parent if the index names a file inside it.
        if let Some(source) = &parent.ignored {
            return Some(source.clone());
        }
        let relative = posix(path.strip_prefix(&self.top).ok()?);
        let found = parent.patterns.pattern_matching_relative_path(
            relative.as_str().into(),
            Some(directory),
            Case::Sensitive,
        )?;
        if found.pattern.is_negative() {
            return None;
        }
        Some((found.source?.to_owned(), found.sequence_number))
    }

    fn directory(&self, path: &Path) -> Arc<Directory> {
        if let Some(state) = self.directories.lock().unwrap().get(path) {
            return Arc::clone(state);
        }
        let state = self.load(path);
        self.directories
            .lock()
            .unwrap()
            .insert(path.to_owned(), Arc::clone(&state));
        state
    }

    fn load(&self, path: &Path) -> Arc<Directory> {
        let parent = if path == self.top {
            Arc::default()
        } else {
            let parent = self.directory(path.parent().unwrap());
            if parent.checkout || parent.ignored.is_some() {
                return parent;
            }
            if vfs::exists(&path.join(".git"))
                && crate::git::open(path)
                    .ok()
                    .and_then(|repo| vfs::canonicalize(repo.workdir()?).ok())
                    .as_deref()
                    == Some(path)
            {
                return Arc::new(Directory {
                    checkout: true,
                    ..Directory::default()
                });
            }
            if let Some(source) = self.matching(&parent, path, true) {
                return Arc::new(Directory {
                    ignored: Some(source),
                    ..Directory::default()
                });
            }
            parent
        };
        let file = path.join(".gitignore");
        if !vfs::is_real_file(&file) {
            return parent;
        }
        let Ok(bytes) = vfs::read(&file) else {
            return parent;
        };
        let mut patterns = parent.patterns.clone();
        if patterns
            .add_patterns_buffer(&bytes, file, Some(&self.top), Default::default())
            .is_err()
        {
            return parent;
        }
        Arc::new(Directory {
            patterns,
            ..Directory::default()
        })
    }
}
