# When string keys hide a record

[Issue #583](https://github.com/mathisarends/smelt/issues/583) · Python 3.14 · December 2026

**A. Stop at review guidance.** Of 29 direct model dumps, only one has strong evidence that the callee recovers a known record. Recognizing even that case requires understanding a dependency injection wrapper. A hint based on the dump alone would mostly flag useful boundary code.

**B. Keep the existing lookup rule scoped to one call.** The 13 assignment runs include three implementations of one internal tree builder. Required keys also occur in stored data. The strongest filter depends on a particular assertion style and misses plausible records elsewhere. Neither study supports a new hint yet.

## Criteria fixed before the independent check

* **A** counts every direct `obj.model_dump(...)` argument to a call, including named arguments and `**`. For manual acceptance, require a validated project model, one ordinary positional or named argument, an unambiguous project function or method and corresponding open dictionary parameter, and at least three distinct literal fields read on that parameter before reassignment. Verify annotations through imports and local bases. Only unwrap an injection annotation if its identity and meaning can be checked. Reject serialization, raw payload storage and other externally defined mapping contracts. Record uncertain dispatch separately.
* **B** groups reads of at least three distinct literal string keys on one bare name in two or more statements of a single statement list. Count loaded subscripts, `.get()` and literal membership separately. **Run** requires consecutive assignments to single names, each with one read on that binding, covering at least three keys. **Required** keeps runs made entirely of direct subscripts. For manual acceptance, require distinct targets followed immediately by an `assert isinstance(target, ...)` for each, and a trace to a project-owned dictionary display with those keys in the same module. Compare repeated shapes separately. Reject decoding, persistence and declared mapping contracts.

These are filters for review. The script enumerates calls, groups and runs. A reviewer checks the type, data flow and ownership conditions. No project modules are imported.

## Results by project

The [manifest](record-snapshots.txt) pins the commits and production package roots. Rows through whisprflow-re reproduce the discovery set. The next two are controls. The last three are independent library snapshots picked to exercise web requests, settings and HTTP protocols. Counts are sites or binding groups, before manual review. The last column is a separate check of [#582](../rules/idioms/inline-dict-lookup.md).

| Project | Python files | A calls | B groups | Runs | Required | #582 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| agentsweep | 25 | 0 | 1 | 0 | 0 | 0 |
| atlassify | 33 | 0 | 2 | 0 | 0 | 0 |
| cara | 286 | 3 | 1 | 0 | 0 | 0 |
| cdpify | 41 | 0 | 0 | 0 | 0 | 0 |
| circadia | 67 | 2 | 10 | 0 | 0 | 0 |
| cordify | 14 | 0 | 0 | 0 | 0 | 0 |
| fastapi-canon | 170 | 5 | 46 | 7 | 3 | 4 |
| harnessed | 233 | 0 | 5 | 0 | 0 | 1 |
| hermes-gateway-client | 25 | 0 | 4 | 0 | 0 | 0 |
| httpxgen | 19 | 1 | 23 | 0 | 0 | 0 |
| hue-beatsync | 22 | 0 | 0 | 0 | 0 | 0 |
| hueify | 62 | 0 | 0 | 0 | 0 | 0 |
| mounted | 32 | 0 | 9 | 2 | 0 | 0 |
| notionary | 90 | 6 | 1 | 1 | 0 | 0 |
| pomod | 13 | 0 | 2 | 0 | 0 | 0 |
| prompster | 238 | 0 | 1 | 0 | 0 | 0 |
| rtvoice | 72 | 3 | 2 | 0 | 0 | 0 |
| snipcast | 21 | 0 | 1 | 0 | 0 | 0 |
| sonosify | 31 | 1 | 0 | 0 | 0 | 0 |
| spotifyify | 53 | 1 | 1 | 0 | 0 | 0 |
| tokenary | 14 | 0 | 4 | 2 | 1 | 1 |
| uxrec | 83 | 3 | 28 | 0 | 0 | 0 |
| vocalbin | 70 | 4 | 1 | 0 | 0 | 0 |
| wakewordkit | 18 | 0 | 2 | 0 | 0 | 0 |
| websearch-keyless-provider-ring | 16 | 0 | 0 | 0 | 0 | 0 |
| whisprflow-re | 14 | 0 | 3 | 1 | 0 | 2 |
| **Discovery** | **1,762** | **29** | **147** | **13** | **4** | **8** |
| z2mify | 24 | 0 | 0 | 0 | 0 | 1 |
| smelt | 218 | 3 | 32 | 2 | 0 | 0 |
| fastapi | 54 | 0 | 6 | 0 | 0 | 1 |
| pydantic-settings | 22 | 0 | 6 | 0 | 0 | 0 |
| httpx | 23 | 0 | 4 | 5 | 0 | 1 |
| **Independent** | **99** | **0** | **16** | **5** | **0** | **2** |

The 26 projects contributed A sites in ten projects, B groups in twenty and runs in five. The independent set adds no direct dumps, so it provides no test of A's precision. Its five runs come from three source locations in one project. These are targeted samples. There is no estimate of recall.

## A. Follow the argument to the receiver

The probe found 16 positional arguments, three named arguments and ten keyword expansions. The following ledger covers all 29. Locations use the starting line of the outer call. A known serializer or expansion ends the review early, without inferring the model from the spelling of a method.

| Sites | Source | Disposition |
| ---: | --- | --- |
| 3 | cara, library 126, [Firecrawl 31](https://github.com/mathisarends/cara/blob/9cbbe20caf64a66a66bfcfe0ff0e3f8ca6bcbd64/cara/extensions/web_search/providers/firecrawl.py#L31), Keenable 24 | YAML and two HTTP bodies |
| 2 | circadia, compact 98, onboarding 76 | Update a mapping with explicitly supplied fields and expand formatting arguments |
| 4 | fastapi-canon, error 188, problem 85, dispatch 140, subscriptions 291 | Two casts and two validation calls on dynamically selected parameter types |
| 1 | fastapi-canon, [subscriptions 91](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/subscriptions.py#L91) | Validated RPC envelope, but [RpcServer.run_bounded](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/server.py#L159) takes `raw_request: object` and forwards it for timeout handling |
| 1 | httpxgen, [selection 183](https://github.com/mathisarends/httpxgen/blob/e051b5bd519f4d8081c8f707819b0f51ad629627/httpxgen/selection.py#L183) | `PathItem` serialized with aliases for recursive OpenAPI rewriting. The helper takes `value: Any` and delegates |
| 6 | notionary, data source, database and shared search 31, page search 27, file upload 62 and 74 | Expanded pagination options |
| 3 | rtvoice, calls 54, peer 183, session 131 | Two JSON encodings and one validation |
| 1 | sonosify, [websocket 207](https://github.com/mathisarends/sonosify/blob/3f60bca4988baa1e5dbb35c002e31c20319c3c66/sonosify/clip/websocket.py#L207) | A local `_MessageHeader` model reaches [from_response](https://github.com/mathisarends/sonosify/blob/3f60bca4988baa1e5dbb35c002e31c20319c3c66/sonosify/errors.py#L40). The `header` parameter is merged with the body. Only `errorCode` is read on the merged payload |
| 1 | spotifyify, [oauth2 257](https://github.com/mathisarends/spotifyify/blob/d79243b4da3dff4098eedd4db85df5dd3bbdb0fa/spotifyify/oauth2/oauth2.py#L257) | `TokenInfo` goes to `CacheHandler.save_token_to_cache(token_info)`. The cache is injectable. The concrete implementation is unresolved and the storage interface owns the dictionary contract |
| 3 | uxrec, [router 53](https://github.com/mathisarends/uxrec/blob/c1f702ff818ac04794d2a91bc50eba3617e17d93/backend/src/uxrec/hub/features/recordings/presentation/router.py#L53), studio API 86 and 120 | One keyword expansion, one strong start command, one single-field process command |
| 4 | vocalbin, Cartesia STT 52, OpenAI realtime 130, STT client 64 and streaming 42 | Two SDK expansions, JSON encoding and a provider payload preserved in [Transcript.raw](https://github.com/mathisarends/vocalbin/blob/2ce8c01b8e5805ac67f0c112897ecaf05c81511f/vocalbin/transcript.py#L6) |

### Why uxrec is worth reviewing

The [route](https://github.com/mathisarends/uxrec/blob/c1f702ff818ac04794d2a91bc50eba3617e17d93/backend/src/uxrec/studio/api.py#L85) declares [StartRecording and ProcessSession](https://github.com/mathisarends/uxrec/blob/c1f702ff818ac04794d2a91bc50eba3617e17d93/backend/src/uxrec/studio/schemas.py#L12) through `StudioCommand(BaseModel)`. The project imports `Console` directly. Tracing the re-export of [fastapi_canon.Inject](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/routing/injection.py#L132) gives `Annotated[T, _MARKER]` for type checking. With that external definition the declared receiver resolves statically. A project-only checker without that knowledge must abstain. A similarly named wrapper or a runtime override gives no such guarantee.

The first bound argument of [Console.start](https://github.com/mathisarends/uxrec/blob/c1f702ff818ac04794d2a91bc50eba3617e17d93/backend/src/uxrec/studio/console.py#L179) is `body: dict[str, Any]`. It reads six fields via `.get()` (pseudonym, consent reference, start URL, consent and two displays) and checks membership and indexes the seventh, retention days. The second bound argument of [Console.process](https://github.com/mathisarends/uxrec/blob/c1f702ff818ac04794d2a91bc50eba3617e17d93/backend/src/uxrec/studio/console.py#L313) reads only language. Both call and receiver are needed to distinguish them.

Pass a typed command through if the application can depend on that type. Otherwise construct an application record at the route. Preserve validation and normalization, aliases and any custom serialization. Here `exclude_none=True` collapses omitted and explicit null retention into absence. Configured study retention takes precedence. Do not silently substitute `exclude_unset`, discard non-null defaults or make a missing choice mandatory. Other contracts may distinguish explicit null via `model_fields_set`. A mechanical rewrite can change all three cases.

## B. Trace the producer

Discovery groups contain 200 subscript reads, 413 `.get()` calls and 102 membership tests. Of 147 groups, 21 use subscripts alone, 48 use only `.get()`, four only membership and 74 mix forms. The 13 runs contain 15 subscripts, 28 gets and one membership test. Seven runs use only gets, four only direct subscripts and two mix forms.

| Runs | Locations and producer | Review |
| ---: | --- | --- |
| 3 | fastapi-canon, [views](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/codegen/names.py#L297), [events](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/codegen/names.py#L384), [streams](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/codegen/names.py#L497) | Each `cursor.setdefault` builds a node. Tree items flow to helpers at lines 322, 409 and 522. Three required fields are immediately asserted to be a dictionary, list and tuple. One internal family |
| 2 | fastapi-canon, [schema emitter](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/codegen/schema_emitter.py#L131) and [SSE generator](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/sse/codegen/ir.py#L606) | The only exactly repeated key set across runs is `properties`, `required`, `additionalProperties`. JSON Schema defines those fields |
| 2 | fastapi-canon, [binary streams](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/codegen/ir.py#L812) and [socket protocol](https://github.com/mathisarends/fastapi-canon/blob/a6bfeaf727580930ce8bf019c7f22492789165f4/fastapi_canon/websockets/codegen/ir.py#L995) | Optional fields from a protocol document |
| 2 | mounted, [dispatch](https://github.com/mathisarends/mounted/blob/b7d370e9c87de8fb3b3cf2d2a10cdcf532cd72a2/src/mounted/rpc/channel.py#L264) and [contract](https://github.com/mathisarends/mounted/blob/b7d370e9c87de8fb3b3cf2d2a10cdcf532cd72a2/src/mounted/rpc/contract.py#L94) | JSON-RPC validation and RPC specification entries. An absent ID, a required method and default parameters have different meanings |
| 1 | notionary, [date mention](https://github.com/mathisarends/notionary/blob/6abf39d6f3ce14f48df758988c1a0fd23c684513/notionary/rich_text/to_rich_text.py#L214) | A local dictionary from regex matches still carries external markup attributes |
| 2 | tokenary, [catalog](https://github.com/mathisarends/tokenary/blob/61ef37e67c10a48d0b5706d5be3cf6a81ec1468f/tokenary/catalog.py#L111) and [bundle index](https://github.com/mathisarends/tokenary/blob/61ef37e67c10a48d0b5706d5be3cf6a81ec1468f/tokenary/catalog.py#L155) | Versioned persisted data. The latter is the fourth all-required run and survives a subscript-only filter |
| 1 | whisprflow-re, [merged responses](https://github.com/mathisarends/whisprflow-re/blob/8902b60158a9a5dce56c1bde112dfe8e7335511b/wisprflow/protocol.py#L48) | An accumulator feeds a typed result. Its optional fields are supplied incrementally by the protocol |

For the tree family, a typed mutable builder node could own `children`, `source_path` and the payload list. Exact key matching misses the varying payload names. Requiring assertions misses the same design with casts or validation. Encouraging developers to remove assertions would make the code worse.

### Broad-only sample and controls

* [Calibration output](https://github.com/mathisarends/circadia/blob/4a77374990b5740107666be5b57f2ea96978730b/engine/src/circadia/cli/report.py#L37) reads a [TypedDict](https://github.com/mathisarends/circadia/blob/4a77374990b5740107666be5b57f2ea96978730b/engine/src/circadia/calibration.py#L19). [Automation construction](https://github.com/mathisarends/cara/blob/9cbbe20caf64a66a66bfcfe0ff0e3f8ca6bcbd64/cara/extensions/automations/queries.py#L51) converts a SQLite row to a domain object. [Worktree checks](https://github.com/mathisarends/agentsweep/blob/265866fbc174aaba533ae1b5b67224f729ba1cb6/agentsweep/cleaners/worktrees.py#L81) consume Git output. [Import selection](https://github.com/mathisarends/httpxgen/blob/e051b5bd519f4d8081c8f707819b0f51ad629627/httpxgen/generator/client.py#L142) tests substrings in generated text. Even mapping identity is uncertain in this broad scan.
* [z2mify](https://github.com/mathisarends/z2mify/blob/66dc807ce07fd4e086067358d4ca7b8e56b36115/z2mify/capabilities/mapping.py#L277) keeps the legacy illuminance spelling and preserves the other feature when both exist. Two distinct names fall below the threshold. [key_of](https://github.com/mathisarends/z2mify/blob/66dc807ce07fd4e086067358d4ca7b8e56b36115/z2mify/exposes.py#L201) accesses a typed attribute. Neither justifies widening the rule.
* Smelt's three dumps are two keyword expansions and one read-only mapping wrapper. The two runs read [policy input](https://github.com/mathisarends/smelt/blob/64e412820d0a57738ff583e8c9a734918371ee9c/smelt/config/policy_format.py#L90) and [briefing metadata](https://github.com/mathisarends/smelt/blob/64e412820d0a57738ff583e8c9a734918371ee9c/smelt/engine/briefing_text.py#L172). The latter is worth reviewing as a presentation contract but lacks the required evidence.
* In the independent sample, [Digest authentication](https://github.com/encode/httpx/blob/e347fb5e93b91f7cf63a575f595f33db8d90fe20/httpx/_auth.py#L243) parses a header. Two [URL parsing sequences](https://github.com/encode/httpx/blob/e347fb5e93b91f7cf63a575f595f33db8d90fe20/httpx/_urlparse.py#L298) each use both keyword overrides and regex captures, producing four binding runs. [FastAPI](https://github.com/fastapi/fastapi/blob/48f3584d8bf2326e26b5ccd4fc26156a49e6937b/fastapi/exceptions.py#L185) reads typed endpoint context. Pydantic Settings [constructs](https://github.com/pydantic/pydantic-settings/blob/22c76710eeaa2e4777d1ddf2afc0074a0bfdc8c6/pydantic_settings/sources/providers/cli.py#L1963) and [flattens](https://github.com/pydantic/pydantic-settings/blob/22c76710eeaa2e4777d1ddf2afc0074a0bfdc8c6/pydantic_settings/sources/providers/cli.py#L1854) a plausible internal record of argument lists. This broad-only case is a concrete blind spot. Reads are combined in expressions and have no corresponding assertion sequence.

## Diagnostic overlap

The uniform selection covered 1,761 discovery modules, with inline exceptions honored and no debt baseline. Compare the same file and outer call line for A, or the statement start for B. These are location matches, not proof that two diagnoses are equivalent.

| Existing rule | Visible findings | Overlap in discovery |
| --- | ---: | --- |
| modeling/excess-literal-key-lookups | 0 | The [CDP adapter](https://github.com/mathisarends/cdpify/blob/856f7e4e9835aa4d221cd9114003294a23ea18dd/cdpify/error.py#L46) has a local exception. Keep the known mapping, three distinct named arguments and three distinct keys in one call |
| typing/implicit-keyword-contract | 35 | One A call, `Totals(**body.model_dump())` |
| modeling/anonymous-dict-return | 24 | One [return statement](https://github.com/mathisarends/uxrec/blob/c1f702ff818ac04794d2a91bc50eba3617e17d93/backend/src/uxrec/studio/state.py#L250) shared by two broad B groups. It concerns the output shape |
| typing/untyped-dict-field | 70 | None |
| typing/untyped-dict-return | 151 | None on the measured lines. Both console method declarations report their return types, independently of the input |

No current diagnostic coincides with the three tree runs or the studio start call. Revisit A with another independently verified receiver and B with a second producer family, including a way to distinguish external contracts without relying on assertion style.

### Separate check of inline lookups

The #582 hint reproduced all eight expected sites in four discovery projects. It flagged [the availability label](https://github.com/mathisarends/z2mify/blob/66dc807ce07fd4e086067358d4ca7b8e56b36115/z2mify/cli.py#L49) and skipped [the complete return](https://github.com/mathisarends/z2mify/blob/66dc807ce07fd4e086067358d4ca7b8e56b36115/z2mify/capabilities/controls.py#L161). The two independent hits are default port tables in [FastAPI](https://github.com/fastapi/fastapi/blob/48f3584d8bf2326e26b5ccd4fc26156a49e6937b/fastapi/telemetry/_asgi.py#L143) and [HTTPX](https://github.com/encode/httpx/blob/e347fb5e93b91f7cf63a575f595f33db8d90fe20/httpx/_urlparse.py#L414). Both fit the syntax. A short table next to a use can still be readable, so the advice remains optional. Smelt and the House Policy both select hint severity.

## Reproduce

Use the repository environment with the native checker built, Git and Python 3.14. Run the following Python from the Smelt root with `uv run python`. It fetches pinned Git objects into an isolated temporary directory and writes JSON Lines to `target`. Omit the last two command arguments for syntax only.

```python
import subprocess
import sys
import tempfile
from pathlib import Path

manifest = Path("docs/benchmarks/record-snapshots.txt")
out = Path("target/record-boundaries.jsonl")
out.parent.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as work:
    for line in manifest.read_text(encoding="utf-8").splitlines():
        project, revision, *_ = line.split()
        repo = Path(work) / project.split("/")[-1]
        subprocess.run(["git", "init", "-q", repo], check=True)
        url = f"https://github.com/{project}.git"
        subprocess.run(["git", "-C", repo, "fetch", "-q", "--depth=1", url, revision], check=True)
    with out.open("wb") as stream:
        subprocess.run([
            sys.executable, "scripts/probe_record_boundaries.py", manifest, work,
            "--smelt", Path(sys.executable).with_name("smelt.exe" if sys.platform == "win32" else "smelt"),
        ], stdout=stream, check=True)
```

The [probe](../../scripts/probe_record_boundaries.py) reads Git archives. It includes shipped helpers and hand-written generators. Package selection keeps standalone scripts, tests, examples, migrations and benchmarks outside the sample. Generated CDP and Hermes domains, generated Hermes headers, templates and generated directories are excluded. Both notionary content module forms enter the AST pass. The duplicate `notionary/page/content.py` is omitted from Smelt because its package has the same import name. For diagnostics the probe copies source into a fresh root with a uniform version 4 configuration. It checks the module count and uses explicit selection, visible hints and no debt.

For each JSON row, count `dumps` and `groups`, flatten each group's `runs`, and count the true `required` flags. A dump records the file, line, zero-based position or keyword, callee and argument. B records statement lines, read kinds and keys. For a run compare keys only on its recorded lines. The final column counts diagnostics with rule `idioms/inline-dict-lookup`.

The earlier exploratory scan reported 162 broad groups in 21 projects. This pass yields 147 in 20. It splits on possible writes, imports, captures and deletions. Separate statement lists never pool reads. Nested statements are scanned separately and comprehensions and lambdas are skipped for B. A walrus on the receiver excludes that statement for the name. Conditional or nested writes may split a surviving binding conservatively. No aliases, mutations through calls or dynamic dispatch are resolved by the probe. It does not infer a key type from membership alone.
