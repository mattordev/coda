# Live workflow regression baseline

Run these checks from the repository root with the development Python
environment active. They use controlled provider responses and local fixtures.

    python -m unittest discover -s tests -p test_voice_web_regressions.py
    python -m unittest discover -s tests -p test_schedule_approval.py
    python -m unittest discover -s tests -p test_voice_recognizer.py
    python -m unittest discover -s tests -p test_cross_provider_routing.py
    python -m unittest discover -s tests -p test_tool_interpretation.py

## Replay cases

| Input or sequence | Expected outcome |
| --- | --- |
| Search for Python HTMLParser, say “stop”, then say “compare the first two sources” | Existing source numbers remain usable within their retention window. The comparison reads only results 1 and 2 and reports whether each supplied evidence. |
| Say “compare the first two sources” in a fresh session | Ask for a search or explicit source selection. No provider-generated action payload should appear in output. |
| Compare sources when the reader returns unsupported content or a navigation-only page | Distinguish a reader error from a successful read without substantive evidence. |
| Say “was that it?” after a tool reply | Handle the follow-up in context. A classifier prediction of `connected` is rejected without connectivity language. |
| Say “confirm” with no pending action | Report that no action is awaiting approval. |
| Request an approved test action in the background, confirm, then ask “did the last background action finish?” | Report the most recently submitted owned job. The same record supplies explicit ID-based status. |
| Force two provider errors followed by a successful attempt | Report recovery while the next eligible attempt runs. Cooldown skips and cancellations do not count as failures. |
| Play background speech containing “system” with the default wakewords and no follow-up window | Treat it as ambient speech. Existing installations can edit their saved wakeword list. |

Use an operator-approved, harmless test action, such as a configured Python
version check, for the live job replay. Exercise scheduling in a temporary
database before using a persistent schedule. Use typed transcripts first to
isolate routing. Repeat through the microphone to cover transcription,
playback, and follow-up windows.

## Classification and latency measurements

For each case, record the expected handling stage, the observed strategy and
canonical intent if one ran, acceptance or clarification, argument validity,
and whether any unintended executor ran. Keep separate counts for correct
routes, wrong routes, false acceptances, missed routes, and unexpected provider
calls. Fixed-handler cases should bypass the classifier. Preserve the failing
transcript and expected outcome when adding a case.

Record queue wait and total wall time from the runtime, then correlate the
provider attempts using the request ID. Record provider order and outcome,
classification attempt duration, time to first visible token, and time to
first spoken output when it can be observed. Separate cold and warm local runs
and record model configuration. Report sample count and median for each group.
Publish a p95 only alongside its sample count. A missing metric stays missing.
See [Request latency telemetry](request-latency-telemetry.md).

The reported search example for Fusion 360 completed in 137.85 seconds and
received its first local server event after 13.5 seconds. This is one historical
observation. The server event does not measure total classifier duration, and
the request also encountered multiple interpretation provider failures. Use
repeatable local measurements before adjusting provider timing defaults.

Run the isolated local classifier with the existing
[workload benchmark](llm-workload-benchmark.md). Select the cases
`demo_web_search`, `demo_ambiguous_followup`, and
`demo_source_followup_without_context` with repeated `--case` flags. These
fixtures score the classifier alone. The real runtime should resolve an active
source follow-up before the classifier runs. The earlier matched sample in the
benchmark report was 9/9 with a 4.131-second median under the optimized settings.
Use its recorded catalogue and settings for historical comparisons.

## Tool phrasing

| Example | Existing contract |
| --- | --- |
| “Search the web for Python HTMLParser limitations” | Search returns ranked snippets and source URLs. It does not read the result pages. |
| “Research whether HTMLParser checks closing tags” | Search, then read a bounded selection of pages and ground the answer in retrieved text. |
| “Read the first source” | Read a specific retained result under the current reader policy. |
| “Take a browser screenshot of docs.python.org” | Use the enabled browser and retain a local PNG. |
| “Run action Python version in background” | Propose a configured fixed action. A separate approval is required before the job starts. |
| “Cancel” | Reject a pending proposal when one exists. Use the explicit job cancellation command with an ID to stop a running job. |
