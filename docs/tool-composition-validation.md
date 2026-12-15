# Tool composition: operator review and validation

Status: implementation in draft review. No release, tag, version bump, promotion,
or completed milestone is authorized by this document. The operator signs off
release separately. Composition defaults off (`CODA_TOOL_COMPOSITION=0`).

## Evidence ledger

- Operator previously reported the initial catalogue/classifier/bundle groups
  passed, with one unspecified skip. That evidence predates the latest runtime
  integration and does not establish that the current tree passes.
- The agent stopped its earlier full suite without a result, then stopped running
  tests at the operator's request. No subsequent test pass is claimed.
- New unit, mock-transport integration and real-stdio integration tests are
  prepared, not executed. Live-model planning, microphone feedback, Windows/Linux
  Python matrices and complete regression evidence remain pending.
- Automatic CI is intentionally skipped on the draft commits. Do not interpret
  absent checks as passing checks.

## Manual automated checks

Run from the repository root when convenient. Preserve complete failures and
skip names/reasons; use disposable fixtures rather than personal data.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_deferred_catalogue.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_local_classifier.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_mcp_bundle_catalog.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_execution_budget.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_composition.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_composition_plan.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_composition_session.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_mcp_intent_runtime.py -v
```

Catalogue checks cover selected schemas, bounds and revoked/revised tools.
Budget checks cover cumulative output/steps, cancellation, deadlines and retry
eligibility. Runner/plan checks cover validated bindings, unknown authority fields,
partial failure and completed effects whose results exceed retention limits.
Runtime checks cover two dependent dispatches, separate approvals, missing-field
resumption, cancellation and an actual disposable stdio server boundary.

Before acceptance, run the existing full suite and errors-only lint using the
repository's normal supported environment, followed by Windows/Linux Python
3.11/3.12 CI at the exact review head. Those runs require operator execution or
explicit later authorization to enable CI.

## Live local-model and interface checks

In a disposable launch environment enable `CODA_TOOL_COMPOSITION=1`, configure a
local provider and only intended fixture tool grants. Do not edit private config
or grant broad filesystem access merely to make a test pass.

1. First create or identify a harmless report inside a configured disposable filesystem export.
   Use its real filename and export/folder alias; ?fixture report? is not an installed file.
   Ask `Find my report in the configured test folder, read it, then summarise it`. Inspect the
   actual plan/dispatch evidence and fetched result; an invented or unsupported
   result path must stop with clarification rather than fabricate success.
2. Ask a research/read/save request with an explicit disposable destination.
   Check each mutation approval describes its exact target/content, and later
   mutations each require their own approval. Never treat a summary as proof a
   file exists: inspect the fixture output independently.
3. Omit a required field; provide it as a single value or requested-fields JSON.
   Ensure the intended step resumes while unrelated approval is not inherited.
4. Cancel during planning, transport work and an approval pause. Verify no later
   step runs, pending approval is consumed/cleared, owned transport work settles,
   and unknown-outcome mutations are not replayed.
5. Revoke a grant or replace configuration while paused. Confirm the old plan
   cannot execute with stale capabilities or approval.
6. Force a deadline, invalid binding, denial and output limit after an actual
   successful mutation. Verify partial feedback distinguishes completed effects
   from remaining work and does not retry the mutation.
7. Repeat representative feedback in manual, voice and headless modes. Progress
   must come from real executor activity, and final speech must remain readable.

Record mocked, real-process, model and acoustic evidence separately. Missing
infrastructure is pending evidence, not a passing or silently removed check.

## Known boundaries requiring sign-off

Natural multi-step requests enter via the `tool_sequence` intent; no special spoken prefix is required. The old compose prefix remains a compatibility shortcut. Plans use granted MCP tools;
no arbitrary executable, scheduling plan, agent delegation or recurrence is
added. Large catalogues use lexical shortlisting, not semantic embeddings. The
planner has no access to prior tool result text; bindings use explicit validated
paths, so model-invented paths fail safely. Each ordinary tool interpretation
uses the existing privacy policy. Default composition limits are eight total
planning/tool steps, 180 seconds, and 12,000 retained characters. There are no
automatic runtime retries. No UI redesign or new dependencies are included.


A save step may explicitly bind path `["$response"]` from an earlier step to
obtain the rendered response as text. The original user question is retained for
interpretation. This binding does not establish that the response is factually
complete; inspect its evidence before accepting research/save quality. The
operator's final release sign-off is still required independently of code review.
