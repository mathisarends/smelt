//! Read-only Git service. No repository handles survive an individual request.
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::Deserialize;
use serde_json::{Value, json};
use std::io::{self, BufRead, Read, Write};
use std::path::{Path, PathBuf};

const LIMIT: u64 = 64 * 1024 * 1024;

#[derive(Deserialize)]
struct Request {
    operation: String,
    root: PathBuf,
    #[serde(default)]
    identifiers: Vec<String>,
    #[serde(default)]
    index_file: Option<PathBuf>,
}

type Error = Box<dyn std::error::Error + Send + Sync>;

/// A repository's top level, HEAD and index, as one read captures them.
pub struct Capture {
    pub repository: PathBuf,
    /// `None` before the first commit.
    pub head: Option<String>,
    /// The index as `git ls-files --stage -z` lists it.
    pub records: Vec<u8>,
    /// The YAML files the index stages.
    pub yaml_paths: Vec<String>,
}

pub(crate) fn open(root: &Path) -> Result<gix::Repository, Error> {
    Ok(gix::discover_opts(
        root,
        Default::default(),
        gix::open::Options::default().bail_if_untrusted(true),
    )?)
}

/// The repository `root` lies in, with its HEAD and the index at
/// `index_file`, relative to the top level, or the repository's own.
pub fn capture(root: &Path, index_file: Option<&Path>) -> Result<Capture, Error> {
    let repo = open(root)?;
    let top = repo.workdir().ok_or("bare repository")?;
    // Match ls-files' repository-relative cwd, including the temporary
    // index Git supplies to partial-commit hooks. Ignore gix-only index
    // config settings that the Git command does not interpret.
    let index_path = index_file
        .map(|path| top.join(path))
        .unwrap_or_else(|| repo.git_dir().join("index"));
    let index =
        gix::index::File::at_or_default(index_path, repo.object_hash(), false, Default::default())?;
    let mut records = Vec::new();
    let mut yaml_paths = Vec::new();
    for entry in index.entries() {
        if entry.mode == gix::index::entry::Mode::DIR {
            return Err("sparse index requires Git expansion".into());
        }
        write!(
            records,
            "{:06o} {} {}	",
            entry.mode.bits(),
            entry.id,
            entry.stage_raw()
        )?;
        records.extend_from_slice(entry.path(&index).as_ref());
        records.push(0);
        let path: &[u8] = entry.path(&index).as_ref();
        if entry.stage_raw() == 0
            && entry.mode != gix::index::entry::Mode::COMMIT
            && entry.mode != gix::index::entry::Mode::SYMLINK
            && (path.ends_with(b".yaml") || path.ends_with(b".yml"))
        {
            // Derive candidates from this exact captured index. Never
            // re-open the index later while applying Python policy.
            yaml_paths.push(std::str::from_utf8(path)?.to_owned());
        }
    }
    let head = repo.head()?.id().map(|id| id.to_string());
    Ok(Capture {
        repository: top.to_path_buf(),
        head,
        records,
        yaml_paths,
    })
}

fn execute(request: Request) -> Result<Value, Error> {
    match request.operation.as_str() {
        "capture" | "index" => {
            let captured = capture(&request.root, request.index_file.as_deref())?;
            let root = captured
                .repository
                .to_str()
                .ok_or("non-UTF-8 repository root")?;
            Ok(json!({
                "repository": root,
                "head": captured.head,
                "records": STANDARD.encode(captured.records),
                "yaml_paths": captured.yaml_paths,
            }))
        }
        "blobs" => {
            let repo = open(&request.root)?;
            let mut blobs = serde_json::Map::new();
            for identifier in request.identifiers {
                let id = gix::hash::ObjectId::from_hex(identifier.as_bytes())?;
                let blob = repo.find_blob(id)?;
                blobs.insert(identifier, json!(STANDARD.encode(&blob.data)));
            }
            Ok(json!({"blobs": blobs}))
        }
        _ => Err("unsupported operation".into()),
    }
}

pub fn serve() -> io::Result<i32> {
    let input = io::stdin();
    let mut input = input.lock();
    let output = io::stdout();
    let mut output = output.lock();
    loop {
        let mut line = Vec::new();
        if input.by_ref().take(LIMIT).read_until(b'\n', &mut line)? == 0 {
            return Ok(0);
        }
        if line.last() != Some(&b'\n') {
            return Err(io::Error::other("oversized Git request"));
        }
        let response = match serde_json::from_slice::<Request>(&line) {
            Ok(request) => match execute(request) {
                Ok(value) => value,
                Err(error) => json!({"fallback": error.to_string()}),
            },
            Err(error) => json!({"fallback": error.to_string()}),
        };
        serde_json::to_writer(&mut output, &response)?;
        output.write_all(b"\n")?;
        output.flush()?;
    }
}
