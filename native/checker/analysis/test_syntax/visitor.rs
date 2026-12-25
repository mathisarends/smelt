//! The flow-sensitive walk of one test module.
use super::binding::{
    Binding, Kind, MONKEYPATCH, annotation_target, fixture_binding, is_mock_call,
    is_mock_constructor, is_patch_call,
};
use super::deadlines::marker_sets_deadline;
use super::scopes::{expression_bindings, local_names, stored_names};
use super::subprocesses::checked_python_assertions;
use super::{
    AwaitedTask, FixtureFunction, Fixtures, HelperReturns, InstanceAttribute, MockObservation,
    NamespaceDouble, ObservationKind, SpecView, StubKind, SubjectCall, SubjectReplacement,
    TestCall, TestFunction, TestModule, dotted_module, nonempty_literal,
};
use crate::checker::analysis::class_attributes::{ClassAttributes, MemberRole};
use crate::checker::analysis::namespace::resolve_relative;
use crate::checker::analysis::nodes::is_constant;
use crate::checker::analysis::repr::int_repr;
use crate::checker::analysis::unparse::unparse;
use crate::checker::analysis::walk::{TreeNode, children, expression_key, nodes_below};
use ruff_python_ast::{
    Arguments, Comprehension, Decorator, ElifElseClause, ExceptHandler, Expr, ExprAttribute,
    ExprCall, ExprContext, Number, Parameters, Stmt, StmtClassDef, StmtFunctionDef, UnaryOp,
};
use ruff_text_size::Ranged;
use std::cmp::Ordering;
use std::collections::{HashMap, HashSet};
use std::sync::Arc;

type Env<'a> = HashMap<&'a str, Arc<Binding>>;

const MAX_RANGE_ARGS: usize = 3;
const NAMESPACE: &str = "types.SimpleNamespace";
const MOCKER_FIXTURES: [&str; 5] = [
    "mocker",
    "class_mocker",
    "module_mocker",
    "package_mocker",
    "session_mocker",
];
const CONSTRUCTORS: [&str; 7] = [
    MONKEYPATCH,
    "asyncio.Event",
    "asyncio.locks.Event",
    "asyncio.Task",
    "asyncio.Future",
    "threading.Event",
    "subprocess.Popen",
];
/// unittest and xunit-style functions that run around each test.
const SETUP_FUNCTIONS: [&str; 14] = [
    "setUp",
    "tearDown",
    "asyncSetUp",
    "asyncTearDown",
    "setUpClass",
    "tearDownClass",
    "setup_method",
    "teardown_method",
    "setup_class",
    "teardown_class",
    "setup_function",
    "teardown_function",
    "setup_module",
    "teardown_module",
];
const MOCK_ASSERTIONS: [&str; 14] = [
    "assert_called",
    "assert_called_once",
    "assert_called_with",
    "assert_called_once_with",
    "assert_any_call",
    "assert_has_calls",
    "assert_not_called",
    "assert_awaited",
    "assert_awaited_once",
    "assert_awaited_with",
    "assert_awaited_once_with",
    "assert_any_await",
    "assert_has_awaits",
    "assert_not_awaited",
];

pub fn is_mock_assertion(name: &str) -> bool {
    MOCK_ASSERTIONS.contains(&name)
}

fn is_mock_control(name: &str) -> bool {
    name.starts_with('_')
        || is_mock_assertion(name)
        || matches!(
            name,
            "attach_mock"
                | "await_args"
                | "await_args_list"
                | "await_count"
                | "call_args"
                | "call_args_list"
                | "call_count"
                | "called"
                | "configure_mock"
                | "method_calls"
                | "mock_add_spec"
                | "mock_calls"
                | "reset_mock"
                | "return_value"
                | "side_effect"
        )
}

fn factory_type(qualified: &str) -> Option<&'static str> {
    match qualified {
        "asyncio.get_running_loop" | "asyncio.get_event_loop" => Some("asyncio.AbstractEventLoop"),
        "asyncio.create_task" => Some("asyncio.Task"),
        "asyncio.ensure_future" => Some("asyncio.Future"),
        _ => None,
    }
}

fn async_factory_type(qualified: &str) -> Option<&'static str> {
    matches!(
        qualified,
        "asyncio.create_subprocess_exec" | "asyncio.create_subprocess_shell"
    )
    .then_some("asyncio.subprocess.Process")
}

/// The function that receives recorded evidence.
#[derive(Clone, Copy)]
enum Slot {
    Test(usize),
    Helper(usize),
}

pub struct TestVisitor<'a, 's> {
    pub result: TestModule<'a>,
    module_name: String,
    envs: Vec<Env<'a>>,
    constructors: &'s HashSet<String>,
    fixtures: &'s Fixtures,
    specs: SpecView<'s>,
    helpers: &'s HashMap<usize, &'a StmtFunctionDef>,
    members: Option<&'s ClassAttributes<'s>>,
    helper_returns: Option<&'s HelperReturns>,
    pub defined_fixtures: Fixtures,
    /// What each helper returns, recorded while only fixtures are collected.
    pub defined_helpers: HelperReturns,
    outputs: Option<Vec<Option<Arc<Binding>>>>,
    yielded: bool,
    test: Option<Slot>,
    depth: usize,
    class_name: Option<&'a str>,
    unittest: bool,
    /// What a `pytest.mark.timeout` on the enclosing classes sets.
    class_deadline: Option<bool>,
    fixtures_only: bool,
    /// Local names bound to a `SimpleNamespace` that holds a mock or lambda.
    namespace_names: HashMap<&'a str, &'a Expr>,
}

/// The callable a decorator names, whether or not it takes arguments.
fn decorator_target(decorator: &Decorator) -> &Expr {
    match &decorator.expression {
        Expr::Call(call) => &call.func,
        other => other,
    }
}

/// The decorators of a test or class as marks, nearest first: Python applies them upwards.
fn applied_marks(decorators: &[Decorator]) -> impl Iterator<Item = &Expr> {
    decorators.iter().rev().map(|item| &item.expression)
}

impl<'a, 's> TestVisitor<'a, 's> {
    pub fn new(
        result: TestModule<'a>,
        (constructors, fixtures): (&'s HashSet<String>, &'s Fixtures),
        specs: SpecView<'s>,
        helpers: &'s HashMap<usize, &'a StmtFunctionDef>,
        fixtures_only: bool,
    ) -> Self {
        let env: Env<'a> = ["all", "any", "range", "tuple"]
            .into_iter()
            .map(|name| (name, Arc::new(Binding::symbol(&format!("builtins.{name}")))))
            .collect();
        Self {
            module_name: dotted_module(result.path),
            result,
            envs: vec![env],
            constructors,
            fixtures,
            specs,
            helpers,
            members: None,
            helper_returns: None,
            defined_fixtures: Fixtures::new(),
            defined_helpers: HelperReturns::new(),
            outputs: None,
            yielded: false,
            test: None,
            depth: 0,
            class_name: None,
            unittest: false,
            class_deadline: None,
            fixtures_only,
            namespace_names: HashMap::new(),
        }
    }

    /// Read attribute types from the project's classes and helper results from `returns`.
    pub fn with_project(
        mut self,
        members: &'s ClassAttributes<'s>,
        returns: &'s HelperReturns,
    ) -> Self {
        self.members = Some(members);
        self.helper_returns = Some(returns);
        self
    }

    pub fn bind_module_helpers(&mut self) {
        let parsed = self.result.parsed;
        for statement in &parsed.module().body {
            if let Stmt::FunctionDef(node) = statement {
                let line = self.result.function_line(node);
                if self.helpers.contains_key(&line) {
                    let binding = self.helper_binding(node, line);
                    self.env_mut().insert(node.name.as_str(), binding);
                }
            }
        }
    }

    pub fn visit_module(&mut self) {
        let parsed = self.result.parsed;
        // A test can see a module-level replacement defined after its body.
        if local_names(&statements(&parsed.module().body)).contains("any") {
            self.env_mut().remove("any");
        }
        for statement in &parsed.module().body {
            self.visit_statement(statement);
        }
        self.result.runner_deadline = self.body_deadline(&parsed.module().body);
    }

    /// What the first `pytest.mark.timeout` among these marks, nearest first, sets.
    fn marked_deadline(&self, marks: impl IntoIterator<Item = &'a Expr>) -> Option<bool> {
        marks.into_iter().find_map(|mark| {
            let Expr::Call(call) = mark else {
                return None;
            };
            (self.qualified(&call.func).as_deref() == Some("pytest.mark.timeout"))
                .then(|| marker_sets_deadline(call))
        })
    }

    /// What the `pytestmark` of a module or class body sets for its tests.
    fn body_deadline(&self, body: &'a [Stmt]) -> Option<bool> {
        let marks = body.iter().rev().find_map(|statement| match statement {
            Stmt::Assign(assign) => match assign.targets.as_slice() {
                [Expr::Name(target)] if target.id.as_str() == "pytestmark" => {
                    Some(assign.value.as_ref())
                }
                _ => None,
            },
            _ => None,
        })?;
        match marks {
            Expr::List(item) => self.marked_deadline(&item.elts),
            Expr::Tuple(item) => self.marked_deadline(&item.elts),
            mark => self.marked_deadline([mark]),
        }
    }

    /// Record which decorators wrap a test and which runner deadline applies to it.
    fn bind_decorators(&mut self, node: &'a StmtFunctionDef) {
        let deadline = self
            .marked_deadline(applied_marks(&node.decorator_list))
            .or(self.class_deadline);
        let decorators = node
            .decorator_list
            .iter()
            .filter_map(|decorator| self.qualified(decorator_target(decorator)))
            .collect();
        if let Some(test) = self.current_test() {
            test.decorators = decorators;
            test.runner_deadline = deadline;
        }
    }

    fn env(&self) -> &Env<'a> {
        self.envs.last().expect("the module scope is never popped")
    }

    fn env_mut(&mut self) -> &mut Env<'a> {
        self.envs
            .last_mut()
            .expect("the module scope is never popped")
    }

    fn source(&self) -> &'a str {
        &self.result.parsed.text.text
    }

    fn current(&mut self) -> Option<&mut TestFunction<'a>> {
        match self.test? {
            Slot::Test(index) => self.result.tests.get_mut(index),
            Slot::Helper(line) => self.result.helpers.get_mut(&line),
        }
    }

    fn qualified(&self, node: &Expr) -> Option<String> {
        self.binding(node).map(|binding| binding.qualified.clone())
    }

    fn binding(&self, node: &Expr) -> Option<Arc<Binding>> {
        match node {
            Expr::Name(name) => self.env().get(name.id.as_str()).cloned(),
            Expr::Call(_) | Expr::Await(_) => self.value_binding(node, false),
            Expr::Attribute(attribute) => self.attribute_binding(attribute),
            _ => None,
        }
    }

    fn attribute_binding(&self, node: &ExprAttribute) -> Option<Arc<Binding>> {
        let parent = self.binding(&node.value)?;
        if parent.kind == Kind::Member {
            return None;
        }
        let attr = node.attr.as_str();
        // One hop only: a typed attribute's own attributes stay members.
        if parent.kind == Kind::Instance
            && parent.provenance != "attribute"
            && !attr.starts_with('_')
            && let Some(class) = self
                .members
                .and_then(|members| members.attribute_class(&parent.qualified, attr))
            && self.constructors.contains(&class)
        {
            return Some(Arc::new(Binding::instance(&class, "attribute")));
        }
        let kind = match parent.kind {
            Kind::Mock => Kind::Mock,
            Kind::Instance => Kind::Member,
            _ => Kind::Symbol,
        };
        let mut binding = Binding::new(
            &format!("{}.{attr}", parent.qualified),
            kind,
            parent.provenance,
        );
        binding.async_callable = parent
            .mock_spec
            .as_deref()
            .filter(|spec| {
                !spec.is_empty()
                    && self
                        .specs
                        .get(spec)
                        .is_some_and(|methods| methods.contains(attr))
            })
            .map(|spec| format!("{spec}.{attr}"));
        binding.mock_origin = parent
            .mock_origin
            .as_deref()
            .filter(|origin| !origin.is_empty())
            .map(|origin| format!("{origin}.{attr}"));
        Some(Arc::new(binding))
    }

    fn value_binding(&self, node: &Expr, context: bool) -> Option<Arc<Binding>> {
        match node {
            Expr::Await(item) => {
                let Expr::Call(call) = item.value.as_ref() else {
                    return None;
                };
                let qualified = self.qualified(&call.func)?;
                let target = async_factory_type(&qualified)?;
                Some(Arc::new(Binding::instance(target, "awaited-factory")))
            }
            Expr::Tuple(tuple)
                if !tuple.elts.is_empty() && !tuple.elts.iter().any(Expr::is_starred_expr) =>
            {
                let mut binding = Binding::nonempty("literal");
                binding.items = Some(
                    tuple
                        .elts
                        .iter()
                        .map(|item| self.value_binding(item, false))
                        .collect(),
                );
                Some(Arc::new(binding))
            }
            Expr::List(_) | Expr::Set(_) | Expr::Dict(_)
                if self.test.is_some() && nonempty_literal(node) =>
            {
                let mut binding = Binding::nonempty("literal");
                binding.mutable = true;
                Some(Arc::new(binding))
            }
            Expr::StringLiteral(_) | Expr::BytesLiteral(_) if nonempty_literal(node) => {
                let mut binding = Binding::nonempty("literal");
                if let Expr::StringLiteral(text) = node {
                    binding.text = Some(text.value.to_str().to_owned());
                }
                Some(Arc::new(binding))
            }
            Expr::Call(call) => self.call_result(call, context),
            other => self.binding(other),
        }
    }

    fn call_result(&self, node: &ExprCall, context: bool) -> Option<Arc<Binding>> {
        if let Some(instance) = self.allocated_instance(node) {
            return Some(instance);
        }
        let callee = self.binding(&node.func)?;
        if callee.kind == Kind::Helper {
            let returns = self.helper_returns?;
            return callee
                .helper_line
                .and_then(|line| returns.get(&line).cloned());
        }
        let qualified = callee.qualified.clone();
        let name = qualified.as_str();
        if name == "builtins.range" {
            return nonempty_range(node).then(|| Arc::new(Binding::nonempty("literal-range")));
        }
        if self.constructors.contains(name)
            || is_mock_constructor(name)
            || CONSTRUCTORS.contains(&name)
        {
            let mut binding = Binding::instance(name, "constructor");
            if binding.kind == Kind::Mock {
                let spec = node
                    .arguments
                    .keywords
                    .iter()
                    .find(|keyword| {
                        keyword
                            .arg
                            .as_ref()
                            .is_some_and(|arg| matches!(arg.as_str(), "spec" | "spec_set"))
                            && !is_constant(&keyword.value)
                    })
                    .map(|keyword| &keyword.value)
                    .or_else(|| node.arguments.args.first());
                binding.mock_spec = spec.and_then(|spec| self.qualified(spec));
                let (line, column) = self.result.parsed.text.position(usize::from(node.start()));
                binding.mock_origin = Some(format!("{}:{line}:{column}", self.result.path));
            }
            return Some(Arc::new(binding));
        }
        if let Some(target) = factory_type(name) {
            return Some(Arc::new(Binding::instance(target, "known-factory")));
        }
        if name == format!("{MONKEYPATCH}.context") {
            return Some(Arc::new(Binding::instance(MONKEYPATCH, "context")));
        }
        if is_patch_call(name)
            && !name.ends_with(".dict")
            && !name.ends_with(".multiple")
            && !name.starts_with(&format!("{MONKEYPATCH}."))
            && (context || name.starts_with("pytest_mock."))
        {
            return patch_result(node, name);
        }
        None
    }

    /// `SimpleNamespace(page=AsyncMock())`: a stand-in holding a mock or lambda,
    /// directly or in a nested namespace.
    fn namespace_double(&self, value: &Expr) -> bool {
        let Expr::Call(call) = value else {
            return false;
        };
        self.qualified(&call.func).as_deref() == Some(NAMESPACE)
            && call
                .arguments
                .keywords
                .iter()
                .any(|keyword| self.holds_double(&keyword.value))
    }

    fn holds_double(&self, value: &Expr) -> bool {
        match value {
            Expr::Lambda(_) => true,
            Expr::Name(name) => {
                self.namespace_names.contains_key(name.id.as_str())
                    || self
                        .binding(value)
                        .is_some_and(|binding| binding.kind == Kind::Mock)
            }
            Expr::Call(call) => {
                self.namespace_double(value)
                    || self.qualified(&call.func).is_some_and(|callee| {
                        is_mock_constructor(&callee) || callee.ends_with(".create_autospec")
                    })
            }
            _ => false,
        }
    }

    /// The namespace stand-ins a call receives as arguments, for the rule to keep
    /// those passed to production code.
    fn record_namespace_doubles(&mut self, node: &'a ExprCall, callee: &str) {
        if callee.is_empty() || callee == NAMESPACE {
            return;
        }
        let arguments = node
            .arguments
            .args
            .iter()
            .chain(node.arguments.keywords.iter().map(|keyword| &keyword.value));
        let mut found = Vec::new();
        for argument in arguments {
            let double = match argument {
                Expr::Name(name) => self.namespace_names.get(name.id.as_str()).copied(),
                other => self.namespace_double(other).then_some(other),
            };
            if let Some(double) = double {
                found.push(NamespaceDouble {
                    node: double,
                    callee: callee.to_owned(),
                });
            }
        }
        self.result.namespace_doubles.extend(found);
    }

    /// `Cls.__new__(Cls)` and `object.__new__(Cls)` allocate an instance of `Cls`.
    fn allocated_instance(&self, node: &ExprCall) -> Option<Arc<Binding>> {
        let Expr::Attribute(attribute) = node.func.as_ref() else {
            return None;
        };
        if attribute.attr.as_str() != "__new__" {
            return None;
        }
        let class = self.qualified(node.arguments.args.first()?)?;
        if !self.constructors.contains(&class) {
            return None;
        }
        let allocates = match attribute.value.as_ref() {
            Expr::Name(name) if name.id.as_str() == "object" => !self.env().contains_key("object"),
            receiver => self.qualified(receiver).as_deref() == Some(class.as_str()),
        };
        allocates.then(|| Arc::new(Binding::instance(&class, "new")))
    }

    /// A private attribute that `monkeypatch.setattr`/`delattr` or `patch.object`
    /// names as a string on a known module, class or instance.
    fn patched_attribute(
        &self,
        node: &'a ExprCall,
        qualified: &str,
    ) -> Option<InstanceAttribute<'a>> {
        let monkeypatch = qualified
            .strip_prefix(MONKEYPATCH)
            .filter(|rest| matches!(*rest, ".setattr" | ".delattr"));
        let object = is_patch_call(qualified) && qualified.ends_with(".object");
        if monkeypatch.is_none() && !object {
            return None;
        }
        let arguments = &node.arguments;
        let keyword = |name: &str| {
            arguments
                .keywords
                .iter()
                .find(|item| item.arg.as_ref().is_some_and(|arg| arg.as_str() == name))
                .map(|item| &item.value)
        };
        let (name_keyword, replacement_keyword) = if object {
            ("attribute", "new")
        } else {
            ("name", "value")
        };
        let named = arguments.args.get(1).or_else(|| keyword(name_keyword))?;
        let Expr::StringLiteral(text) = named else {
            return None;
        };
        let name = text.value.to_str();
        if !name.starts_with('_') || (name.starts_with("__") && name.ends_with("__")) {
            return None;
        }
        // Replacing a private constant with a literal, such as a shorter timeout,
        // swaps a value rather than behaviour.
        let constant = name
            .trim_start_matches('_')
            .chars()
            .all(|item| item.is_ascii_uppercase() || item.is_ascii_digit() || item == '_');
        let replacement = arguments
            .args
            .get(2)
            .or_else(|| keyword(replacement_keyword));
        if constant && replacement.is_some_and(is_constant) {
            return None;
        }
        let owner = self.binding(arguments.args.first()?)?;
        if owner.qualified.is_empty() || !matches!(owner.kind, Kind::Instance | Kind::Symbol) {
            return None;
        }
        Some(InstanceAttribute {
            node: named,
            qualified: format!("{}.{name}", owner.qualified),
            provenance: if owner.kind == Kind::Instance {
                owner.provenance
            } else {
                "import"
            },
        })
    }

    /// The test that receives subject evidence; helpers and fixtures are not followed.
    fn current_test(&mut self) -> Option<&mut TestFunction<'a>> {
        match self.test? {
            Slot::Test(index) => self.result.tests.get_mut(index),
            Slot::Helper(_) => None,
        }
    }

    /// The production class, receiver name, attribute chain and provenance an
    /// attribute chain starts from: `tab.layout_changed`, `pages._client.create_page`.
    fn subject_root(
        &self,
        node: &'a Expr,
    ) -> Option<(String, Option<&'a str>, Vec<&'a str>, &'static str)> {
        let mut chain = Vec::new();
        let mut root = node;
        while let Expr::Attribute(attribute) = root {
            chain.push(attribute.attr.as_str());
            root = &attribute.value;
        }
        chain.reverse();
        let Expr::Name(name) = root else {
            return None;
        };
        let binding = self.binding(root)?;
        if !self.constructors.contains(&binding.qualified) {
            return None;
        }
        let receiver = match binding.kind {
            Kind::Instance => Some(name.id.as_str()),
            Kind::Symbol => None,
            _ => return None,
        };
        Some((
            binding.qualified.clone(),
            receiver,
            chain,
            binding.provenance,
        ))
    }

    /// Whether replacing `chain` on an instance of `class` stubs the subject.
    fn stub_kind(&self, class: &str, chain: &[&str]) -> Option<StubKind> {
        let members = self.members?;
        match chain {
            [] => None,
            [name] => match members.member_role(class, name) {
                MemberRole::Method => Some(StubKind::Method),
                MemberRole::Field if is_private_name(name) => Some(StubKind::PrivateCollaborator),
                _ => None,
            },
            [first, ..] => (is_private_name(first)
                && members.member_role(class, first) != MemberRole::Method)
                .then_some(StubKind::PrivateCollaborator),
        }
    }

    /// A replacement that stands in for behaviour: a mock, lambda or function.
    /// A private collaborator may also be replaced by an instance of a test class.
    /// A replacement that calls the original `name` observes rather than replaces.
    fn replaces_behaviour(&self, value: &'a Expr, collaborator: bool, name: &str) -> bool {
        match value {
            Expr::Lambda(_) => !self.calls_original(TreeNode::Expression(value), name),
            Expr::Call(call) => {
                if self.passes_through(&call.arguments, name) {
                    return false;
                }
                let Some(callee) = self.qualified(&call.func) else {
                    return collaborator && self.local_class(&call.func);
                };
                (is_mock_call(&callee) && !callee.ends_with(".spy") && !callee.ends_with(".patch"))
                    || (collaborator
                        && (self.local_class(&call.func)
                            || (self.specs.contains(&callee)
                                && !self.constructors.contains(&callee))))
            }
            Expr::Name(item) => match self.local_function(item.id.as_str()) {
                Some(function) => !self.calls_original(TreeNode::Statement(function), name),
                None => self
                    .binding(value)
                    .is_some_and(|binding| matches!(binding.kind, Kind::Mock | Kind::Helper)),
            },
            _ => self
                .binding(value)
                .is_some_and(|binding| binding.kind == Kind::Mock),
        }
    }

    /// `wraps=` or a `side_effect` that is the original: the mock calls through.
    fn passes_through(&self, arguments: &Arguments, name: &str) -> bool {
        let originals = self.originals(name);
        arguments.keywords.iter().any(|keyword| {
            match keyword.arg.as_ref().map(|arg| arg.as_str()) {
                Some("wraps") => true,
                Some("side_effect") => is_original(&keyword.value, name, &originals),
                _ => false,
            }
        })
    }

    /// Local names the current test binds to an attribute `name`: `build = Catalog._build`.
    fn originals(&self, name: &str) -> HashSet<&'a str> {
        let Some(statement) = self.current_statement() else {
            return HashSet::new();
        };
        nodes_below(TreeNode::Statement(statement))
            .into_iter()
            .filter_map(|node| match node {
                TreeNode::Statement(Stmt::Assign(assignment))
                    if matches!(assignment.value.as_ref(),
                        Expr::Attribute(attribute) if attribute.attr.as_str() == name) =>
                {
                    match assignment.targets.as_slice() {
                        [Expr::Name(target)] => Some(target.id.as_str()),
                        _ => None,
                    }
                }
                _ => None,
            })
            .collect()
    }

    /// Whether a replacement's body calls the original it replaces.
    fn calls_original(&self, body: TreeNode<'a>, name: &str) -> bool {
        let originals = self.originals(name);
        nodes_below(body).into_iter().any(|node| {
            matches!(node, TreeNode::Expression(Expr::Call(call))
                if is_original(&call.func, name, &originals))
        })
    }

    /// The function named `name` that the current test defines.
    fn local_function(&self, name: &str) -> Option<&'a Stmt> {
        let statement = self.current_statement()?;
        nodes_below(TreeNode::Statement(statement))
            .into_iter()
            .find_map(|node| match node {
                TreeNode::Statement(found @ Stmt::FunctionDef(function))
                    if function.name.as_str() == name =>
                {
                    Some(found)
                }
                _ => None,
            })
    }

    /// Whether `callee` names a class the current test defines.
    fn local_class(&self, callee: &Expr) -> bool {
        let Expr::Name(name) = callee else {
            return false;
        };
        self.current_statement().is_some_and(|statement| {
            nodes_below(TreeNode::Statement(statement))
                .into_iter()
                .any(|node| {
                    matches!(node, TreeNode::Statement(Stmt::ClassDef(class))
                    if class.name.as_str() == name.id.as_str())
                })
        })
    }

    fn current_statement(&self) -> Option<&'a Stmt> {
        match self.test? {
            Slot::Test(index) => self.result.tests.get(index).map(|test| test.statement),
            Slot::Helper(_) => None,
        }
    }

    /// `subject.method = Mock()` and `subject._collaborator.call = lambda: ...`.
    fn record_assigned_stub(&mut self, target: &'a Expr, value: &'a Expr) {
        if !target.is_attribute_expr() || self.current_statement().is_none() {
            return;
        }
        let Some((class, receiver, chain, provenance)) = self.subject_root(target) else {
            return;
        };
        let Some(kind) = self.stub_kind(&class, &chain) else {
            return;
        };
        let collaborator = kind == StubKind::PrivateCollaborator && chain.len() == 1;
        if !self.replaces_behaviour(value, collaborator, chain[chain.len() - 1]) {
            return;
        }
        if let Some(test) = self.current_test() {
            test.replacements.push(SubjectReplacement {
                node: target,
                class,
                receiver,
                chain,
                kind,
                via: "assignment",
                provenance,
            });
        }
    }

    /// `patch.object(subject, "method")` and `monkeypatch.setattr/delattr(subject, "name", ...)`.
    fn record_patched_stub(&mut self, expression: &'a Expr, node: &'a ExprCall, qualified: &str) {
        if self.current_statement().is_none() {
            return;
        }
        let via = match qualified.strip_prefix(MONKEYPATCH) {
            Some(".setattr") => "monkeypatch.setattr",
            Some(".delattr") => "monkeypatch.delattr",
            _ if is_patch_call(qualified) && qualified.ends_with(".object") => "patch.object",
            _ => return,
        };
        let arguments = &node.arguments;
        let keyword = |name: &str| {
            arguments
                .keywords
                .iter()
                .find(|item| item.arg.as_ref().is_some_and(|arg| arg.as_str() == name))
                .map(|item| &item.value)
        };
        let (name_keyword, value_keyword) = if via == "patch.object" {
            ("attribute", "new")
        } else {
            ("name", "value")
        };
        let Some(Expr::StringLiteral(named)) =
            arguments.args.get(1).or_else(|| keyword(name_keyword))
        else {
            return;
        };
        let Some(owner) = arguments.args.first().or_else(|| keyword("target")) else {
            return;
        };
        let Some((class, receiver, mut chain, provenance)) = self.subject_root(owner) else {
            return;
        };
        let name = named.value.to_str();
        chain.push(name);
        let Some(kind) = self.stub_kind(&class, &chain) else {
            return;
        };
        let collaborator = kind == StubKind::PrivateCollaborator && chain.len() == 1;
        let replacement = arguments.args.get(2).or_else(|| keyword(value_keyword));
        let replaces = match via {
            "monkeypatch.delattr" => kind == StubKind::Method,
            "monkeypatch.setattr" => {
                replacement.is_some_and(|value| self.replaces_behaviour(value, collaborator, name))
            }
            // Without `new`, patch.object installs a MagicMock; `wraps` calls through.
            _ => {
                !self.passes_through(arguments, name)
                    && replacement
                        .is_none_or(|value| self.replaces_behaviour(value, collaborator, name))
            }
        };
        if !replaces {
            return;
        }
        if let Some(test) = self.current_test() {
            test.replacements.push(SubjectReplacement {
                node: expression,
                class,
                receiver,
                chain,
                kind,
                via,
                provenance,
            });
        }
    }

    /// `subject.method(...)`, `Subject.method(...)` and `subject(...)`.
    fn record_subject_call(&mut self, node: &'a ExprCall) {
        if self.current_statement().is_none() {
            return;
        }
        let (receiver, method) = match node.func.as_ref() {
            Expr::Attribute(attribute) => (attribute.value.as_ref(), attribute.attr.as_str()),
            callee @ Expr::Name(_) => (callee, ""),
            _ => return,
        };
        let Some(binding) = self.binding(receiver) else {
            return;
        };
        if !self.constructors.contains(&binding.qualified) {
            return;
        }
        let (receiver, method) = match (binding.kind, receiver, method) {
            (Kind::Instance, Expr::Name(name), "") => (Some(name.id.as_str()), "__call__"),
            (Kind::Instance, Expr::Name(name), method) => (Some(name.id.as_str()), method),
            (Kind::Instance, _, method) if !method.is_empty() => (None, method),
            // Constructing a class is not a call on it: the class may be an input.
            (Kind::Symbol, _, method) if !method.is_empty() => (None, method),
            _ => return,
        };
        let call = SubjectCall {
            start: node.start(),
            class: binding.qualified.clone(),
            receiver,
            method,
        };
        if let Some(test) = self.current_test() {
            test.subject_calls.push(call);
        }
    }

    fn visit(&mut self, node: TreeNode<'a>) {
        match node {
            TreeNode::Statement(statement) => self.visit_statement(statement),
            TreeNode::Expression(expression) => self.visit_expression(expression),
            TreeNode::Elif(clauses) => {
                if let Some((clause, rest)) = clauses.split_first()
                    && let Some(test) = &clause.test
                {
                    self.visit_if(test, &clause.body, rest);
                }
            }
            TreeNode::Handler(handler) => self.visit_handler(handler),
            other => self.generic(other),
        }
    }

    fn generic(&mut self, node: TreeNode<'a>) {
        for child in children(node) {
            self.visit(child);
        }
    }

    fn visit_body(&mut self, body: &'a [Stmt]) {
        for statement in body {
            self.visit_statement(statement);
        }
    }

    fn visit_statement(&mut self, statement: &'a Stmt) {
        match statement {
            Stmt::Import(node) => {
                for alias in &node.names {
                    let full = alias.name.as_str();
                    let top = full.split('.').next().unwrap_or(full);
                    let (local, target) = match &alias.asname {
                        Some(name) => (name.as_str(), full),
                        None => (top, top),
                    };
                    self.env_mut()
                        .insert(local, Arc::new(Binding::symbol(target)));
                    self.result.imports.push((statement, full.to_owned()));
                }
            }
            Stmt::ImportFrom(node) => {
                let base = resolve_relative(
                    &self.module_name,
                    false,
                    node.level,
                    node.module.as_ref().map(|name| name.as_str()),
                );
                for alias in &node.names {
                    if alias.name.as_str() == "*" {
                        self.env_mut().clear();
                        continue;
                    }
                    let qualified = if base.is_empty() {
                        alias.name.to_string()
                    } else {
                        format!("{base}.{}", alias.name)
                    };
                    let local = alias.asname.as_ref().unwrap_or(&alias.name).as_str();
                    self.env_mut()
                        .insert(local, Arc::new(Binding::symbol(&qualified)));
                    self.result.imports.push((statement, qualified));
                }
            }
            Stmt::ClassDef(node) => self.visit_class(node),
            Stmt::FunctionDef(node) => self.visit_function(statement, node),
            Stmt::Assert(_) => {
                if let Some(function) = self.current() {
                    function.assertions.push(statement);
                }
                self.generic(TreeNode::Statement(statement));
            }
            Stmt::Return(node) => {
                self.generic(TreeNode::Statement(statement));
                if self.outputs.is_some() {
                    let value = node
                        .value
                        .as_deref()
                        .and_then(|value| self.value_binding(value, false));
                    if let Some(outputs) = &mut self.outputs {
                        outputs.push(value);
                    }
                }
            }
            Stmt::Assign(node) => {
                self.visit_expression(&node.value);
                let binding = self.value_binding(&node.value, false);
                let double = self.namespace_double(&node.value);
                if node.value.is_call_expr()
                    && binding.as_ref().is_some_and(|item| {
                        item.kind == Kind::Instance
                            && item.provenance == "constructor"
                            && self.constructors.contains(&item.qualified)
                    })
                    && let Some(function) = self.current()
                {
                    function.constructions.insert(expression_key(&node.value));
                }
                for target in &node.targets {
                    self.visit_expression(target);
                    self.record_assigned_stub(target, &node.value);
                    self.forget_mock_spec(target);
                    self.bind_target(target, binding.clone());
                    for name in stored_names(target) {
                        self.namespace_names.remove(name);
                    }
                    if double && let Expr::Name(name) = target {
                        self.namespace_names.insert(name.id.as_str(), &node.value);
                    }
                    if matches!(target, Expr::Subscript(_) | Expr::Attribute(_)) {
                        self.forget_mutable();
                        if let Expr::Attribute(attribute) = target
                            && self.qualified(target).as_deref() == Some("sys.executable")
                            && let Expr::Name(owner) = attribute.value.as_ref()
                        {
                            self.env_mut().remove(owner.id.as_str());
                        }
                    }
                }
            }
            Stmt::AnnAssign(node) => {
                self.visit_expression(&node.target);
                if let Some(value) = node.value.as_deref() {
                    self.visit_expression(value);
                    self.forget_mock_spec(&node.target);
                }
                for name in stored_names(&node.target) {
                    self.env_mut().remove(name);
                }
                let annotation = annotation_target(&node.annotation, self.env());
                if node.target.is_name_expr() {
                    let value = node
                        .value
                        .as_deref()
                        .and_then(|value| self.value_binding(value, false));
                    let binding = match value {
                        Some(value)
                            if value.kind == Kind::Nonempty
                                || annotation.as_deref() == Some(value.qualified.as_str()) =>
                        {
                            Some(value)
                        }
                        _ => annotation
                            .as_deref()
                            .filter(|name| !name.is_empty())
                            .map(|name| Arc::new(Binding::instance(name, "annotation"))),
                    };
                    self.bind_target(&node.target, binding);
                } else if node.value.is_some() {
                    self.forget_mutable();
                }
            }
            Stmt::AugAssign(node) => {
                self.visit_expression(&node.value);
                self.forget_mutable();
                for name in stored_names(&node.target) {
                    self.env_mut().remove(name);
                }
            }
            Stmt::Delete(node) => {
                self.forget_mutable();
                for target in &node.targets {
                    self.forget_mock_spec(target);
                    for name in stored_names(target) {
                        self.env_mut().remove(name);
                    }
                }
            }
            Stmt::If(node) => self.visit_if(&node.test, &node.body, &node.elif_else_clauses),
            Stmt::For(node) => {
                self.visit_expression(&node.iter);
                for name in stored_names(&node.target) {
                    self.env_mut().remove(name);
                }
                self.branches(&[statements(&node.body), statements(&node.orelse)]);
            }
            Stmt::While(node) => {
                self.visit_expression(&node.test);
                self.branches(&[statements(&node.body), statements(&node.orelse)]);
            }
            Stmt::With(node) => {
                for item in &node.items {
                    self.visit_expression(&item.context_expr);
                    let binding = self.value_binding(&item.context_expr, true);
                    if let Some(variables) = item.optional_vars.as_deref() {
                        for name in stored_names(variables) {
                            self.env_mut().remove(name);
                        }
                        if let (Expr::Name(name), Some(binding)) = (variables, binding) {
                            self.env_mut().insert(name.id.as_str(), binding);
                        }
                    }
                }
                self.visit_body(&node.body);
            }
            Stmt::Try(node) => {
                let mut bodies = vec![statements(&node.body)];
                bodies.extend(
                    node.handlers
                        .iter()
                        .map(|handler| vec![TreeNode::Handler(handler)]),
                );
                bodies.push(statements(&node.orelse));
                self.branches(&bodies);
                self.visit_body(&node.finalbody);
            }
            Stmt::Match(node) => {
                self.visit_expression(&node.subject);
                for case in &node.cases {
                    let copy = self.env().clone();
                    self.envs.push(copy);
                    for name in expression_bindings(TreeNode::Pattern(&case.pattern)) {
                        self.env_mut().remove(name);
                    }
                    if let Some(guard) = case.guard.as_deref() {
                        self.visit_expression(guard);
                    }
                    self.visit_body(&case.body);
                    self.envs.pop();
                }
                self.forget_mutable();
                for name in local_names(&[TreeNode::Statement(statement)]) {
                    self.env_mut().remove(name);
                }
            }
            _ => self.generic(TreeNode::Statement(statement)),
        }
    }

    fn visit_if(&mut self, test: &'a Expr, body: &'a [Stmt], clauses: &'a [ElifElseClause]) {
        self.visit_expression(test);
        let orelse = match clauses.first() {
            Some(clause) if clause.test.is_some() => vec![TreeNode::Elif(clauses)],
            Some(clause) => statements(&clause.body),
            None => Vec::new(),
        };
        self.branches(&[statements(body), orelse]);
    }

    fn visit_handler(&mut self, handler: &'a ExceptHandler) {
        let ExceptHandler::ExceptHandler(node) = handler;
        if let Some(kind) = node.type_.as_deref() {
            self.visit_expression(kind);
        }
        if let Some(name) = &node.name {
            self.env_mut().remove(name.as_str());
        }
        self.visit_body(&node.body);
    }

    fn branches(&mut self, bodies: &[Vec<TreeNode<'a>>]) {
        for body in bodies {
            let copy = self.env().clone();
            self.envs.push(copy);
            for node in body {
                self.visit(*node);
            }
            self.envs.pop();
        }
        self.forget_mutable();
        let all: Vec<TreeNode<'a>> = bodies.iter().flatten().copied().collect();
        for name in local_names(&all) {
            self.env_mut().remove(name);
        }
    }

    fn forget_mutable(&mut self) {
        self.env_mut().retain(|_, binding| !binding.mutable);
    }

    fn forget_mock_spec(&mut self, target: &Expr) {
        let Expr::Attribute(attribute) = target else {
            return;
        };
        let Some(receiver) = self.binding(&attribute.value) else {
            return;
        };
        let has_spec = receiver
            .mock_spec
            .as_deref()
            .is_some_and(|spec| !spec.is_empty());
        let has_origin = receiver
            .mock_origin
            .as_deref()
            .is_some_and(|origin| !origin.is_empty());
        if !has_spec || !has_origin {
            return;
        }
        for binding in self.env_mut().values_mut() {
            if binding.mock_origin == receiver.mock_origin {
                let mut updated = binding.as_ref().clone();
                updated.mock_spec = None;
                *binding = Arc::new(updated);
            }
        }
    }

    fn bind_target(&mut self, target: &'a Expr, binding: Option<Arc<Binding>>) {
        for name in stored_names(target) {
            self.env_mut().remove(name);
        }
        let Some(binding) = binding else {
            return;
        };
        match target {
            Expr::Name(name) => {
                let value = if binding.kind == Kind::Mock && binding.mock_origin.is_none() {
                    let (line, _) = self
                        .result
                        .parsed
                        .text
                        .position(usize::from(target.start()));
                    let mut updated = binding.as_ref().clone();
                    updated.mock_origin = Some(format!("{}:{line}:{}", self.result.path, name.id));
                    Arc::new(updated)
                } else {
                    binding
                };
                self.env_mut().insert(name.id.as_str(), value);
            }
            Expr::Tuple(_) | Expr::List(_) => {
                let elements = match target {
                    Expr::Tuple(item) => &item.elts,
                    Expr::List(item) => &item.elts,
                    _ => return,
                };
                if let Some(items) = &binding.items
                    && items.len() == elements.len()
                {
                    for (element, value) in elements.iter().zip(items) {
                        self.bind_target(element, value.clone());
                    }
                }
            }
            _ => {}
        }
    }

    fn visit_class(&mut self, node: &'a StmtClassDef) {
        let (class_name, unittest) = (self.class_name, self.unittest);
        let class_deadline = self.class_deadline;
        self.class_deadline = self
            .body_deadline(&node.body)
            .or_else(|| self.marked_deadline(applied_marks(&node.decorator_list)))
            .or(class_deadline);
        for decorator in &node.decorator_list {
            self.visit_expression(&decorator.expression);
        }
        for base in node.bases() {
            self.visit_expression(base);
        }
        for keyword in node.keywords() {
            self.visit_expression(&keyword.value);
        }
        self.unittest = node.bases().iter().any(|base| {
            matches!(
                self.qualified(base).as_deref(),
                Some("unittest.TestCase" | "unittest.IsolatedAsyncioTestCase")
            )
        });
        self.class_name = Some(node.name.as_str());
        let copy = self.env().clone();
        self.envs.push(copy);
        self.visit_body(&node.body);
        self.envs.pop();
        self.class_name = class_name;
        self.unittest = unittest;
        self.class_deadline = class_deadline;
        self.env_mut().remove(node.name.as_str());
        let qualified = format!("{}.{}", self.module_name, node.name);
        if self.specs.contains(&qualified) {
            self.env_mut()
                .insert(node.name.as_str(), Arc::new(Binding::symbol(&qualified)));
        }
    }

    fn visit_function(&mut self, statement: &'a Stmt, node: &'a StmtFunctionDef) {
        let outer_names = std::mem::take(&mut self.namespace_names);
        self.visit_function_body(statement, node);
        self.namespace_names = outer_names;
    }

    fn visit_function_body(&mut self, statement: &'a Stmt, node: &'a StmtFunctionDef) {
        let outer_test = self.test;
        let outer_yielded = self.yielded;
        let line = self.result.function_line(node);
        let fixture = node.decorator_list.iter().any(|decorator| {
            matches!(
                self.qualified(decorator_target(decorator)).as_deref(),
                Some("pytest.fixture" | "pytest_asyncio.fixture")
            )
        });
        let collectable = self.depth == 0
            && self
                .class_name
                .is_none_or(|name| name.starts_with("Test") || self.unittest);
        let collected = collectable && node.name.starts_with("test_");
        if fixture || collectable && SETUP_FUNCTIONS.contains(&node.name.as_str()) {
            let name = self.function_name(node);
            self.result.fixtures.push(FixtureFunction { node, name });
        }
        let helper = !collected && !fixture && self.helpers.contains_key(&line);
        let function = self.function_context(statement, node, line, collected);
        // Nested defaults and decorators run while defining the helper, before any
        // later call-site deadline. Only its body belongs to its summary.
        self.test = if collected { function } else { outer_test };
        if collected {
            self.bind_decorators(node);
        }
        for decorator in &node.decorator_list {
            self.visit_expression(&decorator.expression);
        }
        self.visit_defaults(&node.parameters);
        if self.fixtures_only && !fixture && !helper {
            self.leave_function(node, line, outer_test);
            return;
        }
        self.test = function;
        let scope = if self.class_name.is_some() && self.depth == 0 {
            self.envs[0].clone()
        } else {
            self.env().clone()
        };
        self.envs.push(scope);
        for name in local_names(&statements(&node.body)) {
            self.env_mut().remove(name);
        }
        self.bind_parameters(node, line, collected, fixture);
        let records = fixture || (helper && self.fixtures_only);
        let outer_outputs = std::mem::replace(&mut self.outputs, records.then(Vec::new));
        self.yielded = false;
        self.depth += 1;
        self.visit_body(&node.body);
        self.depth -= 1;
        if fixture {
            self.record_fixture(node);
        } else if helper && self.fixtures_only {
            self.record_helper(node, line);
        }
        self.envs.pop();
        self.outputs = outer_outputs;
        self.yielded = outer_yielded;
        self.leave_function(node, line, outer_test);
    }

    fn visit_defaults(&mut self, parameters: &'a Parameters) {
        for item in parameters.posonlyargs.iter().chain(&parameters.args) {
            if let Some(default) = item.default.as_deref() {
                self.visit_expression(default);
            }
        }
        for item in &parameters.kwonlyargs {
            if let Some(default) = item.default.as_deref() {
                self.visit_expression(default);
            }
        }
    }

    fn bind_parameters(
        &mut self,
        node: &'a StmtFunctionDef,
        line: usize,
        collected: bool,
        fixture: bool,
    ) {
        let parameters = &node.parameters;
        let arguments = parameters
            .posonlyargs
            .iter()
            .chain(&parameters.args)
            .chain(&parameters.kwonlyargs)
            .map(|item| &item.parameter)
            .chain(parameters.vararg.as_deref())
            .chain(parameters.kwarg.as_deref());
        let top_level = self.depth == 0;
        let injected = top_level && (collected || fixture);
        for argument in arguments {
            let name = argument.name.as_str();
            self.env_mut().remove(name);
            let class_key = format!("{}.{name}", self.class_name.unwrap_or("None"));
            let key = if self.fixtures.contains_key(&class_key) {
                class_key.as_str()
            } else {
                name
            };
            let has_fixture = self.fixtures.contains_key(key);
            if collected
                && (has_fixture || name == "request")
                && let Some(test) = self.current_test()
            {
                test.fixture_setup = true;
            }
            let written = argument.annotation();
            let annotation = written.and_then(|item| annotation_target(item, self.env()));
            if injected && let Some(binding) = self.fixtures.get(key).cloned() {
                self.env_mut().insert(name, binding);
            }
            if let Some(target) = annotation.as_deref().filter(|item| !item.is_empty()) {
                let existing = self
                    .env()
                    .get(name)
                    .filter(|item| item.qualified == target)
                    .cloned();
                let value =
                    existing.unwrap_or_else(|| Arc::new(Binding::instance(target, "annotation")));
                self.env_mut().insert(name, value);
            }
            if let Some(binding) = self.env().get(name).cloned()
                && binding.kind == Kind::Mock
                && binding.mock_origin.is_none()
            {
                let mut updated = binding.as_ref().clone();
                updated.mock_origin = Some(format!("{}:{line}:{name}", self.result.path));
                self.env_mut().insert(name, Arc::new(updated));
            }
            let implicit = injected && !has_fixture && annotation.is_none();
            if top_level
                && ((MOCKER_FIXTURES.contains(&name) && implicit)
                    || written.is_some_and(|item| {
                        self.qualified(item).as_deref() == Some("pytest_mock.MockerFixture")
                    }))
            {
                let binding = Binding::new("pytest_mock.MockerFixture", Kind::Symbol, "fixture");
                self.env_mut().insert(name, Arc::new(binding));
            }
            if name == "monkeypatch" && implicit {
                let binding = Binding::instance(MONKEYPATCH, "fixture");
                self.env_mut().insert(name, Arc::new(binding));
            }
        }
        if self.unittest
            && top_level
            && let Some(first) = parameters.args.first()
        {
            let binding = Binding::instance("unittest.TestCase", "unittest-self");
            self.env_mut()
                .insert(first.parameter.name.as_str(), Arc::new(binding));
        }
    }

    fn record_fixture(&mut self, node: &'a StmtFunctionDef) {
        if self.depth != 0 {
            return;
        }
        let outer = &self.envs[self.envs.len() - 2];
        let mut binding = node
            .returns
            .as_deref()
            .and_then(|returns| fixture_binding(returns, outer));
        if let Some(outputs) = &self.outputs
            && let Some(Some(first)) = outputs.first()
            && outputs
                .iter()
                .all(|output| output.as_ref().is_some_and(|item| item == first))
            && (self.yielded || matches!(node.body.last(), Some(Stmt::Return(_))))
        {
            let inferred = first.inferred_fixture();
            if node.returns.is_none() {
                binding = Some(inferred);
            } else if binding
                .as_ref()
                .is_some_and(|item| item.kind == Kind::Mock && item.qualified == inferred.qualified)
            {
                let mut updated = inferred;
                updated.provenance = "fixture-return";
                binding = Some(updated);
            }
        }
        let mut fixture_name = node.name.as_str();
        for decorator in &node.decorator_list {
            if let Expr::Call(call) = &decorator.expression {
                for keyword in &call.arguments.keywords {
                    if keyword
                        .arg
                        .as_ref()
                        .is_some_and(|arg| arg.as_str() == "name")
                        && let Expr::StringLiteral(text) = &keyword.value
                    {
                        fixture_name = text.value.to_str();
                    }
                }
            }
        }
        let key = match self.class_name {
            Some(class_name) => format!("{class_name}.{fixture_name}"),
            None => fixture_name.to_owned(),
        };
        let value = binding.unwrap_or_else(|| Binding::new("", Kind::Symbol, "unknown-fixture"));
        self.defined_fixtures.insert(key, Arc::new(value));
    }

    /// What a helper returns: its annotation, or one known shape every return shares.
    fn record_helper(&mut self, node: &'a StmtFunctionDef, line: usize) {
        let returned = if let Some(returns) = node.returns.as_deref() {
            let outer = &self.envs[self.envs.len() - 2];
            fixture_binding(returns, outer)
                .and_then(|binding| binding.returned_instances("helper-return"))
        } else {
            self.outputs
                .as_ref()
                .and_then(|outputs| {
                    let first = outputs.first()?.as_ref()?;
                    let consistent = outputs
                        .iter()
                        .all(|output| output.as_ref().is_some_and(|item| item == first));
                    (consistent && matches!(node.body.last(), Some(Stmt::Return(_))))
                        .then_some(first)
                })
                .and_then(|first| first.returned_instances("helper-inferred"))
        };
        if let Some(binding) = returned {
            self.defined_helpers.insert(line, Arc::new(binding));
        }
    }

    fn helper_binding(&self, node: &StmtFunctionDef, line: usize) -> Arc<Binding> {
        let mut binding = Binding::new(
            &format!("{}.{}", self.module_name, node.name),
            Kind::Helper,
            "local-helper",
        );
        binding.helper_line = Some(line);
        Arc::new(binding)
    }

    fn leave_function(&mut self, node: &'a StmtFunctionDef, line: usize, test: Option<Slot>) {
        self.test = test;
        self.env_mut().remove(node.name.as_str());
        if self.helpers.contains_key(&line) {
            let binding = self.helper_binding(node, line);
            self.env_mut().insert(node.name.as_str(), binding);
        } else if self.depth == 0 && self.class_name.is_none() && !node.decorator_list.is_empty() {
            let name = format!("{}.{}", self.module_name, node.name);
            if self.result.contexts.recognizes(&name, node.is_async) {
                self.env_mut()
                    .insert(node.name.as_str(), Arc::new(Binding::symbol(&name)));
            }
        }
    }

    fn function_name(&self, node: &StmtFunctionDef) -> String {
        match self.class_name {
            Some(class_name) => format!("{class_name}.{}", node.name),
            None => node.name.to_string(),
        }
    }

    fn function_context(
        &mut self,
        statement: &'a Stmt,
        node: &'a StmtFunctionDef,
        line: usize,
        collected: bool,
    ) -> Option<Slot> {
        if !collected && !self.helpers.contains_key(&line) {
            return None;
        }
        let function = TestFunction::new(statement, node, self.function_name(node));
        if collected {
            self.result.tests.push(function);
            Some(Slot::Test(self.result.tests.len() - 1))
        } else {
            self.result.helpers.insert(line, function);
            Some(Slot::Helper(line))
        }
    }

    fn visit_expression(&mut self, expression: &'a Expr) {
        match expression {
            Expr::Call(node) => self.visit_call(expression, node),
            Expr::Name(node) => {
                let nonempty = node.ctx == ExprContext::Load
                    && self
                        .env()
                        .get(node.id.as_str())
                        .is_some_and(|binding| binding.kind == Kind::Nonempty);
                if nonempty && let Some(function) = self.current() {
                    function
                        .nonempty_iterables
                        .insert(expression_key(expression));
                }
            }
            Expr::Attribute(node) => self.visit_attribute(expression, node),
            Expr::Await(node) => {
                let binding = self.binding(&node.value);
                if let Some(binding) = binding
                    && binding.kind == Kind::Instance
                    && matches!(
                        binding.qualified.as_str(),
                        "asyncio.Task" | "asyncio.Future"
                    )
                    && let Some(function) = self.current()
                {
                    function.awaited_tasks.push(AwaitedTask {
                        node: expression,
                        qualified: binding.qualified.clone(),
                        provenance: binding.provenance,
                    });
                }
                self.generic(TreeNode::Expression(expression));
            }
            Expr::Yield(node) => {
                self.generic(TreeNode::Expression(expression));
                if self.outputs.is_some() {
                    self.yielded = true;
                    let value = node
                        .value
                        .as_deref()
                        .and_then(|value| self.value_binding(value, false));
                    if let Some(outputs) = &mut self.outputs {
                        outputs.push(value);
                    }
                }
            }
            Expr::YieldFrom(_) => {
                self.generic(TreeNode::Expression(expression));
                if let Some(outputs) = &mut self.outputs {
                    outputs.push(None);
                }
            }
            Expr::Named(node) => {
                self.visit_expression(&node.value);
                for name in stored_names(&node.target) {
                    self.env_mut().remove(name);
                }
            }
            Expr::Lambda(node) => {
                let test = self.test;
                if let Some(parameters) = node.parameters.as_deref() {
                    self.visit_defaults(parameters);
                }
                let copy = self.env().clone();
                self.envs.push(copy);
                self.test = None;
                if let Some(parameters) = node.parameters.as_deref() {
                    let names = parameters
                        .posonlyargs
                        .iter()
                        .chain(&parameters.args)
                        .chain(&parameters.kwonlyargs)
                        .map(|item| &item.parameter)
                        .chain(parameters.vararg.as_deref())
                        .chain(parameters.kwarg.as_deref());
                    for parameter in names {
                        self.env_mut().remove(parameter.name.as_str());
                    }
                }
                self.visit_expression(&node.body);
                self.envs.pop();
                self.test = test;
            }
            Expr::ListComp(node) => {
                self.visit_comprehension(&node.generators, &[Some(&node.elt)]);
            }
            Expr::SetComp(node) => {
                self.visit_comprehension(&node.generators, &[Some(&node.elt)]);
            }
            Expr::DictComp(node) => {
                self.visit_comprehension(
                    &node.generators,
                    &[node.key.as_deref(), Some(&node.value)],
                );
            }
            Expr::Generator(node) => {
                let test = self.test;
                // Only the outer iterable is evaluated in this scope at construction.
                if let Some(first) = node.generators.first() {
                    let nonempty = self
                        .value_binding(&first.iter, false)
                        .is_some_and(|binding| binding.kind == Kind::Nonempty);
                    if nonempty && let Some(function) = self.current() {
                        function
                            .nonempty_iterables
                            .insert(expression_key(&first.iter));
                    }
                }
                self.test = None;
                self.visit_comprehension(&node.generators, &[Some(&node.elt)]);
                self.test = test;
            }
            _ => self.generic(TreeNode::Expression(expression)),
        }
    }

    fn visit_comprehension(
        &mut self,
        generators: &'a [Comprehension],
        values: &[Option<&'a Expr>],
    ) {
        let copy = self.env().clone();
        self.envs.push(copy);
        for generator in generators {
            self.visit_expression(&generator.iter);
            for name in stored_names(&generator.target) {
                self.env_mut().remove(name);
            }
            for condition in &generator.ifs {
                self.visit_expression(condition);
            }
        }
        for value in values.iter().flatten() {
            self.visit_expression(value);
        }
        self.envs.pop();
        self.forget_mutable();
    }

    fn visit_call(&mut self, expression: &'a Expr, node: &'a ExprCall) {
        self.record_subject_call(node);
        if let Some(binding) = self.binding(&node.func) {
            self.record_namespace_doubles(node, &binding.qualified);
            if let Some(patched) = self.patched_attribute(node, &binding.qualified) {
                self.result.patched_attributes.push(patched);
            }
            self.record_patched_stub(expression, node, &binding.qualified);
            let call = Arc::new(TestCall {
                node: expression,
                qualified: binding.qualified.clone(),
                provenance: binding.provenance,
                mock_receiver: binding.kind == Kind::Mock,
                helper_line: binding.helper_line,
                without_receiver: self.without_receiver(&node.func, &binding),
            });
            self.result.calls.push(Arc::clone(&call));
            if self.test.is_some() {
                let checked = checked_python_assertions(
                    node,
                    &binding.qualified,
                    &|item| self.qualified(item),
                    &|item| self.literal_text(item),
                );
                let nonempty = self
                    .value_binding(expression, false)
                    .is_some_and(|result| result.kind == Kind::Nonempty);
                let replaces_clock = binding.qualified == format!("{MONKEYPATCH}.setattr")
                    && node.arguments.args.len() > 1
                    && self.qualified(&node.arguments.args[0]).as_deref()
                        == Some("asyncio.AbstractEventLoop")
                    && matches!(&node.arguments.args[1],
                        Expr::StringLiteral(text) if text.value.to_str() == "time");
                if let Some(function) = self.current() {
                    function.calls.push(call);
                    if checked {
                        function.child_assertions.push(expression);
                    }
                    if nonempty {
                        function
                            .nonempty_iterables
                            .insert(expression_key(expression));
                    }
                    if replaces_clock {
                        function.clock_replacements.push(expression);
                    }
                }
            }
        }
        if let Expr::Attribute(attribute) = node.func.as_ref() {
            let name = attribute.attr.as_str();
            if is_mock_assertion(name) && name != "assert_not_called" {
                let kind = if name.contains("await") {
                    ObservationKind::Await
                } else {
                    ObservationKind::Call
                };
                self.record_observation(expression, &attribute.value, kind);
            }
        }
        self.generic(TreeNode::Expression(expression));
        // Unknown calls can mutate an escaped local collection, including through a
        // closure or alias. Earlier evidence stays valid; later reads need their own.
        self.forget_mutable();
    }

    /// Whether a call target is a function, a class or a method of a class.
    ///
    /// The owner of an attribute has to be an imported module or a known class: any
    /// other name can hold an object that carries state from one call to the next.
    fn without_receiver(&self, target: &Expr, binding: &Binding) -> bool {
        let defined = |item: &Binding| {
            matches!(
                (item.kind, item.provenance),
                (Kind::Symbol, "import") | (Kind::Helper, "local-helper")
            )
        };
        let Expr::Attribute(attribute) = target else {
            return target.is_name_expr() && defined(binding);
        };
        self.binding(&attribute.value).is_some_and(|owner| {
            let name = owner.qualified.as_str();
            let module = || {
                self.result.imports.iter().any(|(statement, module)| {
                    statement.is_import_stmt()
                        && module
                            .strip_prefix(name)
                            .is_some_and(|rest| rest.is_empty() || rest.starts_with('.'))
                })
            };
            defined(&owner) && (self.specs.contains(name) || module())
        })
    }

    fn record_observation(&mut self, node: &'a Expr, receiver: &'a Expr, kind: ObservationKind) {
        if self.test.is_none() {
            return;
        }
        let Some(binding) = self.binding(receiver) else {
            return;
        };
        let (Some(async_callable), Some(origin)) = (
            binding
                .async_callable
                .as_deref()
                .filter(|item| !item.is_empty()),
            binding
                .mock_origin
                .as_deref()
                .filter(|item| !item.is_empty()),
        ) else {
            return;
        };
        let observation = MockObservation {
            node,
            origin: origin.to_owned(),
            receiver: unparse(self.source(), receiver),
            kind,
            async_callable: async_callable.to_owned(),
            provenance: binding.provenance,
        };
        if let Some(function) = self.current() {
            function.mock_observations.push(observation);
        }
    }

    fn visit_attribute(&mut self, expression: &'a Expr, node: &'a ExprAttribute) {
        let qualified = self
            .attribute_binding(node)
            .map(|item| item.qualified.clone());
        let receiver = self.binding(&node.value);
        if let Some(owner) = &receiver
            && owner.kind == Kind::Mock
            && matches!(
                owner.provenance,
                "constructor" | "fixture-inferred" | "fixture-return"
            )
            && !is_mock_control(node.attr.as_str())
            && let Some(origin) = &owner.mock_origin
        {
            self.result.mock_object_uses.insert(origin.clone());
        }
        if qualified.as_deref() == Some("asyncio.AbstractEventLoop.time")
            && node.ctx == ExprContext::Store
            && let Some(function) = self.current()
        {
            function.clock_replacements.push(expression);
        }
        if let Some(name) = qualified.filter(|name| !name.is_empty()) {
            match &receiver {
                Some(owner) if owner.kind == Kind::Instance => {
                    if node.ctx == ExprContext::Load {
                        // A typed attribute's binding names its class; the read
                        // stays a member of its owner.
                        self.result.instance_attributes.push(InstanceAttribute {
                            node: expression,
                            qualified: format!("{}.{}", owner.qualified, node.attr),
                            provenance: owner.provenance,
                        });
                    }
                }
                _ => self.result.attributes.push((expression, name)),
            }
        }
        if node.ctx == ExprContext::Load {
            match node.attr.as_str() {
                "called" | "call_count" | "call_args" | "call_args_list" => {
                    self.record_observation(expression, &node.value, ObservationKind::Call);
                }
                "await_count" | "await_args" | "await_args_list" => {
                    self.record_observation(expression, &node.value, ObservationKind::Await);
                }
                _ => {}
            }
        }
        self.generic(TreeNode::Expression(expression));
    }

    fn literal_text(&self, node: &Expr) -> Option<String> {
        match node {
            Expr::StringLiteral(text) => Some(text.value.to_str().to_owned()),
            Expr::Name(name) => self
                .env()
                .get(name.id.as_str())
                .and_then(|binding| binding.text.clone()),
            _ => None,
        }
    }
}

/// `subject.name`, or a local name bound to such an attribute.
fn is_original(value: &Expr, name: &str, originals: &HashSet<&str>) -> bool {
    match value {
        Expr::Attribute(attribute) => attribute.attr.as_str() == name,
        Expr::Name(item) => originals.contains(item.id.as_str()),
        _ => false,
    }
}

/// A single leading underscore, not a dunder name.
fn is_private_name(name: &str) -> bool {
    name.starts_with('_') && !(name.starts_with("__") && name.ends_with("__"))
}

fn statements(body: &[Stmt]) -> Vec<TreeNode<'_>> {
    body.iter().map(TreeNode::Statement).collect()
}

fn patch_result(node: &ExprCall, qualified: &str) -> Option<Arc<Binding>> {
    let new_position = if qualified.ends_with(".object") { 2 } else { 1 };
    if node.arguments.args.len() > new_position
        || node.arguments.keywords.iter().any(|keyword| {
            keyword
                .arg
                .as_ref()
                .is_none_or(|arg| matches!(arg.as_str(), "new" | "new_callable"))
        })
    {
        return None;
    }
    Some(Arc::new(Binding::instance(
        "unittest.mock.MagicMock",
        "patch-result",
    )))
}

/// A signed integer of any size, as a sign and its decimal digits.
#[derive(Clone, PartialEq, Eq)]
struct Whole {
    negative: bool,
    digits: String,
}

impl Whole {
    fn zero() -> Self {
        Self {
            negative: false,
            digits: "0".to_owned(),
        }
    }

    fn is_zero(&self) -> bool {
        self.digits == "0"
    }

    fn compare(&self, other: &Self) -> Ordering {
        let magnitude = self
            .digits
            .len()
            .cmp(&other.digits.len())
            .then_with(|| self.digits.cmp(&other.digits));
        match (self.negative, other.negative) {
            (false, false) => magnitude,
            (true, true) => magnitude.reverse(),
            (true, false) => Ordering::Less,
            (false, true) => Ordering::Greater,
        }
    }
}

fn literal_whole(node: &Expr) -> Option<Whole> {
    let (negative, value) = match node {
        Expr::UnaryOp(item) if item.op == UnaryOp::USub => (true, item.operand.as_ref()),
        other => (false, other),
    };
    let Expr::NumberLiteral(number) = value else {
        return None;
    };
    let Number::Int(int) = &number.value else {
        return None;
    };
    let text = int_repr(int).replace('_', "");
    let trimmed = text.trim_start_matches('0');
    let digits = if trimmed.is_empty() { "0" } else { trimmed };
    Some(Whole {
        negative: negative && digits != "0",
        digits: digits.to_owned(),
    })
}

fn nonempty_range(node: &ExprCall) -> bool {
    let arguments = &node.arguments;
    if !arguments.keywords.is_empty()
        || arguments.args.is_empty()
        || arguments.args.len() > MAX_RANGE_ARGS
    {
        return false;
    }
    let Some(values) = arguments
        .args
        .iter()
        .map(literal_whole)
        .collect::<Option<Vec<_>>>()
    else {
        return false;
    };
    let (start, stop, step) = match values.as_slice() {
        [stop] => (Whole::zero(), stop.clone(), None),
        [start, stop] => (start.clone(), stop.clone(), None),
        [start, stop, step] => (start.clone(), stop.clone(), Some(step.clone())),
        _ => return false,
    };
    match step {
        Some(step) if step.is_zero() => false,
        Some(step) if step.negative => start.compare(&stop) == Ordering::Greater,
        _ => start.compare(&stop) == Ordering::Less,
    }
}
