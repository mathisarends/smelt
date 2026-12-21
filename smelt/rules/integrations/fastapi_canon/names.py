from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class RedundantServerName(Rule):
    integration = Integration.FASTAPI_CANON
    import_roots = frozenset({"fastapi_canon"})
    name = "fastapi-canon/redundant-server-name"
    code = name
    category = Category.FASTAPI_CANON
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module's only FastAPI Canon server has a redundant prefix.",
        rationale="The declaring module already identifies the feature. Smelt checks a single direct McpServer assignment at module scope, even when sibling modules register all handlers. It resolves import aliases and skips multiple instances, local factories, composition aliases, reassignments and occupied names.",
        bad='from fastapi_canon.integrations.mcp import McpServer\n\ncatalog_server = McpServer("catalog")',
        good='from fastapi_canon.integrations.mcp import McpServer\n\nserver = McpServer("catalog")',
        fix="Use server or _server and update imports and decorator references manually. Preserve public exports, registered tool and method names, namespaces and mounts. Use an alias at composition sites that need to distinguish multiple instances.",
        canonical="Name a module's sole FastAPI Canon McpServer server or _server",
        config=("rules", "overrides"),
    )


class RedundantChannelName(Rule):
    integration = Integration.FASTAPI_CANON
    import_roots = frozenset({"fastapi_canon"})
    name = "fastapi-canon/redundant-channel-name"
    code = name
    category = Category.FASTAPI_CANON
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module's only FastAPI Canon channel has a redundant prefix.",
        rationale="The declaring module already identifies the feature. Smelt checks a single direct WebSocketChannel assignment at module scope, even when sibling modules register all handlers. It resolves import aliases and skips multiple instances, local factories, composition aliases, reassignments and occupied names.",
        bad='from fastapi_canon.websockets import WebSocketChannel\n\ncatalog_channel = WebSocketChannel(namespace="catalog")',
        good='from fastapi_canon.websockets import WebSocketChannel\n\nchannel = WebSocketChannel(namespace="catalog")',
        fix="Use channel or _channel and update imports and decorator references manually. Preserve public exports, registered tool and method names, namespaces and mounts. Use an alias at composition sites that need to distinguish multiple instances.",
        canonical="Name a module's sole FastAPI Canon WebSocketChannel channel or _channel",
        config=("rules", "overrides"),
    )
