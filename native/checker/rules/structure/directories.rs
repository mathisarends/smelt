//! layout/forbidden-directory: directories whose name the project does not allow.
use super::{StructureContext, StructureFinding};

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    context
        .files
        .forbidden_directories()
        .iter()
        .map(|path| {
            let name = path.rsplit('/').next().unwrap_or(path);
            StructureFinding {
                message: format!("directory name \"{name}\" is forbidden: {path}/"),
                path: path.clone(),
                hint: "Move or delete the files in this directory.".to_owned(),
                ..StructureFinding::default()
            }
        })
        .collect()
}
