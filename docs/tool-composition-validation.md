# Tool composition: operator review and validation

Status: implementation accepted for integration into develop; release is pending.
No release, tag, version bump, main promotion,
or completed milestone is authorized by this document. The operator signs off
release separately. Composition defaults off (`CODA_TOOL_COMPOSITION=0`).

## Current acceptance

The operator accepted the corrected voice workflow on 16 December and requested
feature merge and completed-card cleanup. The final code revision is `44b975c`;
its complete local run passes 1,544 tests with 20 platform/privilege skips.
The final organization-hosted CI results, merge commit and board transitions are
recorded in PR #331 and #276; they must be green before feature integration.
This documentation-only status update does not alter that tested code. Earlier
results and failed cases below are historical evidence, not alternative claims
that incomplete checks passed. Release #278 remains a separate sign-off gate.

## Evidence ledger

- Automated code validation at commit `f7876fc`: the full local Windows suite
  passed 1,520 tests in 401.730 seconds with 20 platform/privilege skips.
- Manually dispatched CI passed on Windows/Ubuntu Python 3.11/3.12
  ([test matrix](https://github.com/mattordev/coda/actions/runs/49552816832)),
  [optional browser checks](https://github.com/mattordev/coda/actions/runs/49552822213)
  and [lint](https://github.com/mattordev/coda/actions/runs/49552827861).
- The first full run found one assertion expecting the former generic missing-
  arguments error. The revised test explicitly checks the missing-field signal,
  single provider call and no replay; the corrected full suite passed.
- Mocked dispatch and disposable real-stdio evidence are automated tests, not
  live-model or acoustic proof. The operator's initial live planner attempt
  failed before any tool step. Natural-language routing was then added and
  validated with integration fixtures; fresh live-model acceptance is pending.
- The operator subsequently authorized agent-run tests. Earlier stopped runs and
  pre-integration catalogue results are historical, not latest-head evidence.
- Skip-CI commit markers remain; the passing CI runs were dispatched explicitly
  at the validated code revision. Later documentation-only evidence updates do
  not change that code. No merge, promotion, tag or release has occurred.

## Local-model replay after binding-format correction

On 16 December, the metadata-only pass was changed to select tool names only;
it no longer proposes ungrounded arguments/bindings. Selected-tool schemas and
request-scoped server JSON Schema constraints shape the final plan. The host
still rejects literal/bound collisions and same/future-step references.
`$file` resolves only a unique, complete observed filesystem-search result.

A direct real local-model replay of the report request then completed search and
read through the actual bundled stdio server and generated a local-LLM summary.
The temporary in-memory manager granted only search/read; no mutation or cloud
provider was used, and no pending sequence remained. This proves the text/model/
process path, not microphone recognition or audible playback. The synthetic
report contains an expected-summary section, so this is not an independent
summarisation-quality benchmark.

All 88 relevant planner/runner/provider/generation/session/runtime/workload tests
and errors-only lint passed for the correction. Earlier full-suite/platform
results remain tied to their earlier recorded revision; a complete latest-head
matrix and final operator voice acceptance remain outstanding. Release stays held.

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


## Repeated voice request and directory-plan variation

Voice request 6dbbb19a completed actual filename search, file read and local-LLM
summary in 30.43 seconds. The next voice request, after disabling debug, chose
list_directory instead of search_files and stopped at the dependent read binding.
This was not a second successful run or proof of repeated reliability.

The correction derives listing child paths only from host-verified request
provenance and observed safe child names. It filters a named find target and
binds a unique complete file; it rejects traversal, missing provenance, ambiguity
and partial observations. No model-supplied root becomes authority. The planner
prefers search for a named file and documents that $file also supports a verified
listing.

Post-correction evidence: eight session tests, seven planner tests and 38 runtime
integration tests pass (53 total), plus lint. A real listing/read replay with a
fixed plan and local summary passes; two additional fully local-model-planned
search/read/summary replays pass. All use a temporary in-memory manager granting
only list/search/read. This is text/model/server evidence, not new audible
playback acceptance, comprehensive reliability or final release sign-off.


## Final operator acceptance and research/save audit

On 16 December the operator confirmed the directory-plan correction fixed their
live voice workflow and requested merge/release readiness and board cleanup.
That accepts the find/read/summarise playback increment; it does not publish a
release or make unobserved scenarios pass.

The release audit found research/save requests were intercepted by the older
single-purpose web handler. Dependent requests now reach intent routing first,
while deterministic native commands retain precedence. A research/save plan must
include an actual source step and bind saved content to an observed prior result;
it cannot degrade into saving invented text when research is unavailable.
Intermediate interpretation receives the research question separately from the
later save instruction, so the summary model does not falsely refuse an action
the host will execute.

`tests/test_composition_research_save.py` exercises actual disposable stdio
research and filesystem servers, with no model/network dependency in its normal
unit run. Its explicit `--live` mode uses the configured local model. The live
audit produced a factual 455-byte source-bound summary, verified no file existed
before approval, verified one actual save, and verified repeated confirmation
did not replay it. All files/grants were temporary and removed on cleanup.
This is controlled-source research/save evidence, not a public-web research
benchmark or new acoustic save test. A fixture-startup failure during audit was
excluded from successful research evidence; its bare dict output annotation was
corrected before the accepted run.

Final whole-suite/platform check results and the exact reviewed code commit are
recorded on PR #331 and #276. Version metadata remains 1.5.8 until release
preparation under #278. Merge, promotion, tagging and publication remain separate
operator decisions; unfinished reliability #321/#318 is not silently closed.
