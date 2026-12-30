from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferNamedMappingKey(Rule):
    name = "typing/prefer-named-mapping-key"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Mappings of one project class use str keys in three or more modules.",
        rationale=(
            "Mapping[str, RunSummary] does not say whether the key is the run ID, "
            "the job name or the source path. Every module that receives the "
            "mapping has to look that up where it is filled. The rule reports "
            "str-keyed mappings of one project class once when at least three "
            "modules of a root package declare them in parameters, results or "
            "class attributes. A key declared through a type alias or NewType is "
            "named already. The check cannot see what a key means: one class may "
            "be indexed by ID in one module and by name in another."
        ),
        bad=(
            "# storage.py\n"
            "def load_summaries() -> dict[str, RunSummary]: ...\n\n"
            "# processing.py\n"
            "def process(known: Mapping[str, RunSummary] | None = None) -> None: ...\n\n"
            "# report.py\n"
            "class Report:\n"
            "    summaries: Mapping[str, RunSummary]"
        ),
        good=(
            "# domain.py\n"
            "type RunId = str\n\n"
            "# storage.py\n"
            "def load_summaries() -> dict[RunId, RunSummary]: ...\n\n"
            "# processing.py\n"
            "def process(known: Mapping[RunId, RunSummary] | None = None) -> None: ...\n\n"
            "# report.py\n"
            "class Report:\n"
            "    summaries: Mapping[RunId, RunSummary]"
        ),
        fix=(
            "Read where each mapping is filled and looked up. If they share one "
            "key, declare a type alias beside the class, or reuse the name the "
            "project already has, and use it in each location. Name separate "
            "indexes separately. Use TypeAlias where the project supports Python "
            "versions before 3.12."
        ),
        canonical=(
            "Name a str key with a type alias when modules share a mapping of a "
            "project class, such as dict[RunId, RunSummary] with type RunId = str"
        ),
        config=("rules", "overrides"),
        smell="A reader cannot tell from the signature which string the mapping is indexed by.",
        no_smell="Independent indexes of one class, or a key that the class or parameter name makes obvious; suppress the finding with that reason.",
        repair="Declare one type alias of str for the shared key and use it in every location that --verbose lists.",
    )
