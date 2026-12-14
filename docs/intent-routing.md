# Intent Routing

Intent routing is the part of CODA that works out which command a message is
asking for. It is kept separate from command execution so command modules can
focus on doing the work.

## Startup

CODA sets the router up after loading the command modules:

1. Command files are loaded from `commands` or from the command cache.
2. Each module is checked for a valid `INTENT` and callable `run` function.
3. The discovered intents are added to an `IntentRegistry`.
4. `create_router()` builds the configured list of detection strategies.
5. The completed router is stored by `utils/on_command.py` for incoming
   messages.

The command cache stores module paths, not a separate copy of the intent
metadata. The module remains the source of truth.

When an enabled system policy grants scheduled actions, the host also registers
the `schedule_action` intent. Its schema lists current approved action IDs and
literal time/timezone fields. It uses the existing local classifier and argument
extraction path, followed by the scheduler's host validation and one-use approval;
it is not an MCP server. Exact natural-language scheduling templates bypass
model work before generic routing. See [system execution and scheduling](system-execution-policy.md).

## Request Flow

The default strategy order is:

```text
exact name or alias
        ↓
declared natural-language example
        ↓
command name or alias used as a prefix
        ↓
local classifier, when enabled
```

The rule-based strategies run first because they are quick and predictable.
The local classifier is only used when those rules do not find an accepted
intent.

Each strategy returns an `IntentResult`. The router uses its confidence score
to decide what happens next:

- `0.75` and above is accepted.
- `0.40` to below `0.75` needs clarification.
- Below `0.40` is treated as unmatched.

Rule-based matches currently use a confidence of `1.0`. If more than one
strategy returns a clarification candidate, the router keeps the strongest
one. Equal scores keep the earlier strategy result.

The runtime asks for clarification when the router reports an uncertain match.
Scheduling additionally retains a bounded draft for missing action/time/timezone
values. A draft is separate from approval and cannot save or execute work.
Genuinely unmatched ordinary messages can continue to the normal LLM fallback;
an explicit unsupported scheduling request gets a non-executing explanation.

## Dispatcher

An accepted result is converted into an `IntentRequest`. This carries the
matched intent, original message, confidence score and strategy name.
It can also carry explicit structured `arguments` for an external tool.

`IntentDispatcher` then:

1. Looks up an executor using the intent's canonical name.
2. Calls its `execute(request)` method. Native commands are wrapped by a
   `NativeCommandAdapter`, which still calls the module's `run(request)`.
3. Returns a structured `ToolResult` through `execute()`, or its boolean
   `success` field through the compatible `dispatch()` method.

Missing executors, invocation exceptions and invalid executor results become
structured failures. Executors are registered separately from intent metadata;
both native and external executors use the same lookup and execution path.
See [Tool Execution](tool-execution.md) for the result contract, external
argument validation and a complete example.

A command should return `True` when it handled the request and `False` when it
could not complete it. Once an intent has been accepted and dispatched, a
failed command does not fall through to general LLM chat. This avoids running
a different action after the user already matched a command.

## Example

Given this intent:

```python
INTENT = Intent(
    name="connected",
    description="Checks if CODA can reach the internet.",
    aliases=("connectivity", "network status"),
    examples=(
        "Are we connected?",
        "Do we have an internet connection?",
    ),
)
```

These messages all select `connected`, but by different strategies:

```text
connected                         -> exact_match
network status                    -> exact_match
connected please                  -> command_prefix
Are we connected?                 -> example_match
```

Messages that do not match a rule may still be classified locally from the
intent name, description, aliases, examples and parameters.

## Main Files

| File | Responsibility |
| --- | --- |
| `ai/intents/models.py` | Intent, result and request data models |
| `ai/intents/registry.py` | Intent registration, lookup and validation |
| `ai/intents/discovery.py` | Builds a registry from loaded command modules |
| `ai/intents/router.py` | Detection strategies and confidence handling |
| `ai/intents/factory.py` | Configures the default strategy order |
| `ai/intents/local_classifier.py` | Local model prompt and response validation |
| `ai/intents/dispatcher.py` | Resolves and executes native or external adapters |
| `ai/tools/` | Shared execution protocol, results, adapters and schema validation |
| `utils/on_command.py` | Connects routing, dispatch and LLM fallback |

For the command module contract and a copyable example, see
[Command Modules](command-modules.md).

## Tests

MCP tools enter the same registry and strategies as built-in commands. The local
classifier also receives input schemas and can return arguments for a selected
tool; external validation and permissions remain execution responsibilities.
Ambiguous candidates ask for clarification. Accepted tool failures stop without
an unrelated conversation fallback; genuinely unmatched messages retain fallback.
See the [MCP walkthrough](mcp-framework-walkthrough.md) for the complete runtime
path, argument extraction, explicit confirmation and bounded result context.

Run the intent tests with:

```powershell
python -m unittest discover -s tests -p "test_intent_*.py" -v
```

Run the complete test suite with:

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

## Runtime boundaries and extension points

The runtime creates a request context before calling `utils/on_command.py`.
Pending approvals, explicit system operations, and recognized contextual tool
follow-ups can resolve there before generic intent dispatch. MCP discovery
populates the same registry as native commands. Tool argument validation,
permissions, confirmation, and execution remain downstream of selection.
Ordinary conversation uses the provider router only after the current request
has no accepted tool route.

A future strategy can return the existing `IntentResult` contract and be
registered through `ai/intents/factory.py`. Its confidence and clarification
behavior must be evaluated against the current strategy order and thresholds.
Preserve cancellation, trace correlation, privacy at provider boundaries, and
the dispatcher's independent validation and approval checks. Tool metadata and
the active catalogue can change as discovery or permissions change. Any strategy
that caches candidates must account for those changes.

Use the [live workflow regression baseline](live-workflow-regressions.md) to
check resolved routes, false acceptances, and provider latency before changing
strategy order or enabling a new strategy.

### Deferred schemas for larger catalogues

Catalogues with more than 16 intents use a selection call containing bounded
short descriptions and no input schemas. If a schema-bearing intent is selected,
a second classifier call receives only that intent and its schema. Selection-call
arguments are discarded. The existing host executor still validates arguments,
permissions and approval; selection grants no authority. Smaller catalogues keep
the existing single-call path and deterministic routing remains first.

MCP discovery invalidates cached entries when a server is removed, disabled,
untrusted or has a changed configuration revision. Discovery results from a
superseded revision are discarded rather than restored into the cache.

The classifier has a host-owned payload budget (64,000 characters by default,
configurable through `LocalClassifierStrategy(max_payload_chars=...)`). Aliases
and examples are individually bounded. Oversized requests fail before provider
invocation; schemas are never cut to fit. Extraction cannot raise the confidence
assigned by the selection call. This is a character bound, not a token estimate.

Developer validation for deferred catalogues (run manually):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_deferred_catalogue.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_local_classifier.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_mcp_bundle_catalog.py -v
```

The first group checks deferred schema exposure, small-catalogue compatibility,
confidence preservation, payload rejection and discovery cache invalidation. The
other groups retain existing classifier and MCP configuration/permission coverage.

Routing refreshes its MCP registry from a permission/revision-checked cached
snapshot before deterministic matching. Empty discovery also replaces the old
registry. A snapshot performs no server connection; current execution policy
continues to be checked at dispatch. The additional snapshot/configuration
replacement regressions must be run manually after this refinement.
