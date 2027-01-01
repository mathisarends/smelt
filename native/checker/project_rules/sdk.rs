//! The modules a rule file can import from. Each names a domain and its selectors.
use crate::checker::settings::RuleDomain;
use ruff_python_ast::{Expr, StmtAssign, StmtImportFrom};
use std::collections::{HashMap, HashSet};

#[derive(Debug)]
pub(super) struct Sdk {
    pub module: &'static str,
    /// Without a domain, the selector decides, as it always did in `smelt.rules`.
    pub domain: Option<RuleDomain>,
    subjects: &'static [&'static str],
    pack: &'static [&'static str],
}

const VERBS: [&str; 2] = ["forbid", "require"];

pub(super) static STYLE: Sdk = Sdk {
    module: "smelt.style",
    domain: Some(RuleDomain::Style),
    subjects: &[
        "calls",
        "classes",
        "comments",
        "identifiers",
        "instances",
        "modules",
        "strings",
    ],
    pack: &[
        "RulePack",
        "Handlers",
        "Keyword",
        "ResponseKeywords",
        "instance_name",
        "decorator_keywords",
        "redundant_response",
        "forwarding_factory",
    ],
};

pub(super) static ARCHITECTURE: Sdk = Sdk {
    module: "smelt.architecture",
    domain: Some(RuleDomain::Architecture),
    subjects: &["calls", "identifiers", "imports", "modules", "strings"],
    pack: &["RulePack", "Handlers", "separate_declarations"],
};

pub(super) static LEGACY: Sdk = Sdk {
    module: "smelt.rules",
    domain: None,
    subjects: &[
        "calls",
        "classes",
        "comments",
        "identifiers",
        "imports",
        "instances",
        "modules",
        "packages",
        "strings",
    ],
    pack: &[
        "RulePack",
        "Handlers",
        "Keyword",
        "ResponseKeywords",
        "instance_name",
        "decorator_keywords",
        "redundant_response",
        "separate_declarations",
        "forwarding_factory",
    ],
};

impl Sdk {
    pub fn of(domain: Option<RuleDomain>) -> &'static Self {
        match domain {
            Some(RuleDomain::Style) => &STYLE,
            Some(RuleDomain::Architecture) => &ARCHITECTURE,
            None => &LEGACY,
        }
    }

    fn named(module: &str) -> Option<&'static Self> {
        [&STYLE, &ARCHITECTURE, &LEGACY]
            .into_iter()
            .find(|sdk| sdk.module == module)
    }

    pub fn selects(&self, subject: &str) -> bool {
        self.subjects.contains(&subject)
    }

    /// The prefix of a local rule is fixed, so a domain module asks only for the name.
    pub fn code(&self, name: &str) -> Result<String, String> {
        if self.domain.is_none() {
            return Ok(name.to_owned());
        }
        if name.contains('/') {
            return Err(format!(
                "name the rule without a prefix, Smelt adds project/: {name}"
            ));
        }
        Ok(format!("project/{name}"))
    }

    fn missing(&self, name: &str) -> String {
        if self.pack.contains(&name) {
            return format!("{name} is for rule packs, see smelt extensions build");
        }
        if self.domain.is_some() {
            if name == "packages" {
                return "require modules with architecture.packages in smelt.yml instead of packages"
                    .into();
            }
            if let Some(other) = [&STYLE, &ARCHITECTURE]
                .into_iter()
                .find(|sdk| sdk.selects(name) || sdk.pack.contains(&name))
            {
                return format!(
                    "{name} is part of {}, so declare the rule in a separate file",
                    other.module
                );
            }
        }
        format!("import a supported {} name: {name}", self.module)
    }

    /// How to say what a method of `smelt.rules` or the other domain said.
    fn retired(&self, subject: &str, method: &str) -> Option<&'static str> {
        let imports = subject == "imports";
        Some(match method {
            "excluding_package" if imports => "use not_from_package to skip a caller",
            "excluding_package" => "use not_in_package to skip a package",
            "in_package" if imports => "use from_package to select the caller",
            "in_layer" if imports => "use from_layer to select the caller",
            "in_member" => "enable the rule in the member's smelt.yml instead of using in_member",
            "only_in_modules" if self.domain == Some(RuleDomain::Style) => {
                "only_in_modules limits where a call may live, so declare it with smelt.architecture"
            }
            _ => return None,
        })
    }

    /// The scope step a method stands for. Other methods keep their name.
    pub fn scope<'a>(&self, subject: &str, method: &'a str) -> Result<&'a str, String> {
        let imports = subject == "imports";
        if self.domain.is_some() {
            match method {
                "not_from_package" if imports => return Ok("excluding_package"),
                "not_in_package" if !imports => return Ok("excluding_package"),
                _ => {}
            }
            if let Some(repair) = self.retired(subject, method) {
                return Err(repair.into());
            }
        }
        Ok(match method {
            "from_package" if imports => "in_package",
            "from_layer" if imports => "in_layer",
            _ => method,
        })
    }
}

/// The names a declaration file has bound so far.
#[derive(Default)]
pub(super) struct Bindings<'a> {
    sdk: Option<&'static Sdk>,
    imported: HashSet<&'a str>,
    constants: HashMap<&'a str, Vec<&'a str>>,
}

impl<'a> Bindings<'a> {
    pub fn sdk(&self) -> &'static Sdk {
        self.sdk.unwrap_or(&LEGACY)
    }

    pub fn import(&mut self, node: &'a StmtImportFrom, pack: bool) -> Result<(), String> {
        let module = node.module.as_deref().unwrap_or_default();
        let sdk = Sdk::named(module)
            .filter(|_| node.level == 0)
            .ok_or("import from smelt.style or smelt.architecture")?;
        if let Some(first) = self.sdk
            && first.module != sdk.module
        {
            return Err(format!(
                "this file declares {} rules, move the {} rules to a file of their own",
                first.module, sdk.module
            ));
        }
        self.sdk = Some(sdk);
        for alias in &node.names {
            let name = alias.name.as_str();
            if alias.asname.is_some() {
                return Err(format!("import {name} without an alias"));
            }
            if !(VERBS.contains(&name) && !pack
                || sdk.selects(name)
                || pack && sdk.pack.contains(&name))
            {
                return Err(sdk.missing(name));
            }
            self.imported.insert(name);
        }
        Ok(())
    }

    /// A tuple of strings that selectors unpack, such as `containing_words(*WORDS)`.
    pub fn constant(&mut self, node: &'a StmtAssign) -> Result<(), String> {
        let ([Expr::Name(target)], Expr::Tuple(items)) = (&*node.targets, &*node.value) else {
            return Err("expected a constant such as WORDS = (\"first\", \"second\")".into());
        };
        let name = target.id.as_str();
        if items.elts.is_empty() {
            return Err(format!("expected at least one string in {name}"));
        }
        let values = items
            .elts
            .iter()
            .map(literal)
            .collect::<Result<Vec<_>, _>>()?;
        if self.imported.contains(name) || self.constants.insert(name, values).is_some() {
            return Err(format!("{name} is already defined"));
        }
        Ok(())
    }

    pub fn resolve(&self, expr: &'a Expr) -> Result<&'a str, String> {
        if let Expr::Name(name) = expr
            && self.imported.contains(name.id.as_str())
        {
            return Ok(name.id.as_str());
        }
        Err(format!(
            "use a name imported directly from {}",
            self.sdk().module
        ))
    }

    pub fn strings(&self, args: &'a [Expr]) -> Result<Vec<&'a str>, String> {
        let mut values = Vec::with_capacity(args.len());
        for arg in args {
            let Expr::Starred(starred) = arg else {
                values.push(literal(arg)?);
                continue;
            };
            let constant = match &*starred.value {
                Expr::Name(name) => self.constants.get(name.id.as_str()),
                _ => None,
            };
            values.extend(constant.ok_or("unpack a tuple of strings defined above in this file")?);
        }
        Ok(values)
    }
}

pub(super) fn literal(expr: &Expr) -> Result<&str, String> {
    if let Expr::StringLiteral(text) = expr {
        let value = text.value.to_str();
        if !value.trim().is_empty() && !value.contains('\0') {
            return Ok(value);
        }
    }
    Err("expected a non-empty string literal".into())
}
