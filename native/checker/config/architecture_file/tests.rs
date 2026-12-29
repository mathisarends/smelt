use super::compile;
use serde_json::{Value, json};

fn parse(text: &str) -> Value {
    compile(text, "layout.smelt", [].into_iter()).unwrap().0
}

#[test]
fn independent_relations_grant_only_the_product_with_exact_exceptions() {
    let source = "\
root company.app
features units
between features { run -> port }
dependencies {
    orders -> items, customers
    items -> customers
}
exceptions {
    allow orders.task -> items.port
    deny orders.run -> customers.port
}
layers {
    port -> []
    run -> port
    task -> run
}";
    let (arch, map) = compile(source, "layout.smelt", [].into_iter()).unwrap();
    assert_eq!(arch["features"]["root"], "company.app.units");
    assert_eq!(
        arch["cross_feature"],
        json!({
            "default": "deny",
            "allow": [
                {"from": "items.run", "to": "customers.port"},
                {"from": "orders.run", "to": "items.port"},
                {"from": "orders.task", "to": "items.port"}
            ]
        })
    );
    assert_eq!(map.location("dependencies orders"), "layout.smelt:5");
    assert_eq!(map.location("between features run"), "layout.smelt:3");
    assert_eq!(
        map.location("exceptions deny orders.run -> customers.port"),
        "layout.smelt:10"
    );
}

#[test]
fn rows_are_static_and_independent_of_declaration_order() {
    let first = "root api\nfeatures units\nlayers { port -> [] }\n";
    let second = "public { feature * -> port }\nrequired { feature * -> port }\n";
    let arch = parse(&format!("{first}{second}"));
    assert_eq!(
        arch,
        parse(&format!("\u{feff}# heading\r\n{second}{first}"))
    );
    assert_eq!(
        arch["cross_feature"],
        json!({"default": "deny", "allow": []})
    );
    assert_eq!(
        arch["packages"]["api.units.*"],
        json!({
            "match": "api.units.*", "public": ["port"], "require_public": false, "required": ["port"]
        })
    );
}

#[test]
fn package_groups_bind_flat_and_central_modules() {
    let bindings =
        parse("root .\nlayers { client -> [] }\ngroups { client = api_client, sdk.models }");
    assert_eq!(
        bindings["layer_modules"]["client"],
        json!(["api_client", "sdk.models"])
    );
    let central =
        parse("root api\nfeatures units\nlayers { driver -> [] }\ngroups { driver = metrics }");
    assert_eq!(central["layer_modules"]["driver"], json!(["api.metrics"]));
    assert_eq!(central["features"]["layer_paths"], "by_name");
}

#[test]
fn no_block_can_override_an_existing_grant() {
    let cases = [
        ("dependencies { a -> b, b }", "duplicate target"),
        ("dependencies { a -> a }", "inside a feature"),
        (
            "groups { use = units.orders.use }",
            "outside the feature package",
        ),
        ("external { use -> *, allowed }", "on its own"),
        ("public { feature * -> bad* }", "invalid public entry"),
        ("required { feature * -> ** }", "required module names"),
        ("composition { units.orders.private }", "outside features"),
        ("wiring { units.**.provider }", "invalid wiring module"),
        ("layers { core -> [] }", "duplicate 'layers'"),
        ("exec('code')", "unknown declaration"),
        ("between features { use -> unknown }", "unknown layer"),
    ];
    for (row, reason) in cases {
        let input = format!("root api\nfeatures units\nlayers {{ use -> [] }}\n  {row}");
        let error = compile(&input, "file.smelt", [].into_iter()).unwrap_err();
        assert!(
            error.starts_with("4:3:") && error.contains(reason),
            "{error}"
        );
    }
}

#[test]
fn conflicting_inline_policy_is_rejected() {
    let input = "root app\nfeatures units\nlayers { core -> [] }\nwiring { units.*.provider }";
    for key in [
        "layers",
        "features",
        "cross_feature",
        "composition_root",
        "wiring_scope",
    ] {
        let error = compile(input, "layout.smelt", [key].into_iter()).unwrap_err();
        assert!(
            error.contains(&format!("architecture.{key} conflicts")),
            "{error}"
        );
    }
}

#[test]
fn wrapping_a_list_does_not_create_a_new_row_or_hide_an_error() {
    let prefix =
        "root app\nfeatures units\nlayers { api -> [] }\nbetween features { api -> api }\n";
    let wrapped =
        "dependencies {\n  orders -> users, # comment\n            items,\n            stock\n}";
    let flat = "dependencies { orders -> users, items, stock }";
    assert_eq!(
        parse(&format!("{prefix}{flat}")),
        parse(&format!("{prefix}{wrapped}"))
    );
    for row in [
        "orders -> users,\n        users",
        "orders -> users,\n   items -> stock",
        "orders -> users,\nitems",
        "orders -> [],\n    users",
        "orders -> users,",
    ] {
        let input = format!("{prefix}dependencies {{\n{row}\n}}");
        assert!(
            compile(&input, "file.smelt", [].into_iter()).is_err(),
            "{input}"
        );
    }
}
