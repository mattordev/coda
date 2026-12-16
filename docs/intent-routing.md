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

### Opt-in dependent tool requests

Set `CODA_TOOL_COMPOSITION=1` in the launch environment to enable natural multi-step requests through the existing intent router and
manual/voice/headless entry point. The host advertises `tool_sequence` to the local
classifier for dependent requests such as find/read/summarise and research/save.
Users do not need to say an internal command. Default is disabled. Existing commands and scheduling remain available.
The local planner receives names and short descriptions, not every tool schema.
A deterministic lexical shortlist limits large catalogues to 32 relevant tools;
ambiguous cutoff ties ask the operator to narrow the request rather than silently
choosing a tool. This is not semantic/embedding discovery.

The planner can only use currently granted MCP tools. Each planned tool is
resolved again and its actual schema validates arguments and explicit prior-result
bindings before dispatch. Every step uses the common dispatcher and current
operator permission/approval checks. Bindings cannot select tools or authority.
No schedule, executable, or permission is generated by the planner.

A missing argument pauses the intended step. Reply with the value for a single
field, or a JSON object containing only the requested fields. Invalid supplied
values stop the sequence; they are never coerced or silently repaired. Each
required approval is for its exact current step, expires on the normal host
confirmation deadline, and does not approve later steps. `cancel`, stop,
configuration reload, shutdown and superseding requests clear pending state.
Single-tool missing-field requests reuse this bounded clarification session.

The shared host budget counts planning and tool steps (eight total), duration
(180 seconds including clarification/approval waits), and retained result/reply
characters (12,000). A cancellation event propagates to model/tool operations;
the deadline signals that event. Existing transport timeouts/cleanup still apply.
No automatic tool retry is currently enabled: failed or unknown-outcome writes
are never replayed. Optional retry-accounting primitives default to one retry
and require explicitly safe known-outcome reads, but the runtime conservatively
stops rather than invoking them. Permissions cannot be relaxed by a model.

The final response reports verified completed steps plus the last available
response, or a partial stop reason. An output-budget failure after successful
dispatch still counts the completed effect. Existing executor lifecycle feedback
is reused; planning does not claim a tool has run. Prior result data goes only
into validated tool arguments; ordinary tool interpretation retains the existing
privacy and bounded-context policy. No new UI, listener or cloud planner is added.

No new dependencies or private configuration migration is required. Existing
structured schedule commands and optional scheduler timezone settings are
unchanged. Composition is not released or accepted until operator tests and
live evidence pass; see [the validation checklist](tool-composition-validation.md).

The reserved result-binding path `["$response"]` selects the earlier rendered
response as text (for example, save a researched summary). Other paths address
actual tool result fields. A deadline clears retained paused arguments/results
and prevents approval resumption. Single-field clarification treats obvious new
commands as superseding requests rather than using them as argument values.

### Natural filesystem locations

Pending argument replies accept plain folder descriptions (for example, "in the
live validation folder"), an absolute path, or requested-fields JSON. Manual input
preserves a reply verbatim instead of interpreting a wakeword inside a pathname.
Clarification identifies the selected tool. Bundled read/list/search tools resolve
relative names within current configured workspaces; spoken spaces can match
hyphens/underscores only when there is exactly one accessible match. Desktop,
Documents and Downloads aliases require an existing configured grant and never
expand filesystem permissions. Ambiguous, blocked and linked locations are refused.

Planning selects identities from metadata first, then receives actual input
schemas for only the selected tools to produce the final argument plan. Both
model calls count toward the existing shared step/time budget.

Natural folder searches enable the bundled filesystem search's `natural_name`
mode. It compares the requested words with actual observed filename words,
ignoring case, separators and word order; an extension need not be spoken.
Conventional explicit glob searches retain their original default behaviour.
All plausible names are returned within the existing traversal/grant limits.
Composition refuses to read from an empty, ambiguous or partial file-search
result and explains that the name or folder must be narrowed, rather than
blindly binding the first result or inventing a pathname. This is bounded name
matching, not an unrestricted semantic search of file contents.

Dependent research/save requests are routed through intent selection before the
single-purpose research/source handler. Research/save plans must bind saved
content to an observed source result; a one-step invented save is rejected.
Intermediate summary questions exclude the later save instruction. The host
owns that action and its separate approval.
