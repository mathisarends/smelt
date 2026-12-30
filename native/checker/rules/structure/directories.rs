//! layout/forbidden-directory: directories whose name the project does not allow.
use super::{StructureContext, StructureFinding};

pub fn check(context: &StructureContext<'_>) -> Vec<StructureFinding> {
    context
        .files
        .forbidden_directories()
        .iter()
        .filter_map(|path| {
            let name = path.rsplit('/').next()?;
            let repair = context.project.forbidden_directories.get(name)?;
            Some(StructureFinding {
                message: format!("directory name \"{name}\" is forbidden: {path}/"),
                path: path.clone(),
                hint: repair.clone(),
                ..StructureFinding::default()
            })
        })
        .collect()
}
