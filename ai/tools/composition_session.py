"""One request-local sequence with approval and argument pauses."""
from copy import deepcopy
import json
import re
from pathlib import Path, PureWindowsPath
from threading import Event, Timer
import time

from ai.tools.composition import _bound_value
from ai.tools.execution_budget import ExecutionBudget, ExecutionLimits, BudgetExceeded
from ai.tools.validation import MissingArguments, compile_input_schema, validate_arguments


class SequenceCancellation:
    def __init__(self):
        self.local = Event()
        self.parent = None

    def is_set(self):
        return self.local.is_set() or (self.parent is not None and self.parent.is_set())

    def set(self):
        self.local.set()

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            if deadline is not None and time.monotonic() >= deadline:
                return self.is_set()
            self.local.wait(0.05 if deadline is None else min(0.05, max(0, deadline - time.monotonic())))
        return True


def _listing_binding_data(outcome, request):
    """Derive paths from host provenance plus actually observed child names."""
    payload = outcome.data.get("structuredContent", outcome.data) if isinstance(outcome.data, dict) else None
    if not isinstance(payload, dict) or payload.get("kind") != "directory_listing":
        return outcome.data
    context = outcome.host_context
    if not isinstance(context, dict) or context.get("tool") != "list_directory":
        raise ValueError("Directory listing has no verified host path.")
    root = context.get("arguments", {}).get("path")
    if not isinstance(root, str) or not Path(root).is_absolute():
        raise ValueError("Directory listing has no verified absolute path.")
    target = re.search(r"\bfind\s+(?:(?:the|my)\s+)?(.+?)\s+in\s+", request, re.I)
    def words(value):
        return set(re.findall(r"[^\W_]+", value.casefold()))
    requested = words(target[1]) if target else None
    entries = payload.get("entries")
    if not isinstance(entries, list) or len(entries) > 10000:
        raise ValueError("Directory listing is invalid or exceeds its bound.")
    matches = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "file":
            continue
        name = entry.get("name")
        if (not isinstance(name, str) or name in ("", ".", "..")
                or any(char in name for char in '/\\')
                or PureWindowsPath(name).drive or Path(name).name != name):
            raise ValueError("Directory listing contains an invalid child name.")
        if requested and not requested.issubset(words(name)):
            continue
        matches.append(dict(entry, path=str(Path(root) / name)))
    return {"structuredContent": {"kind": "filesystem_search", "matches": matches,
        "partial": payload.get("partial") is True or payload.get("truncated") is True}}


class CompositionSession:
    def __init__(self, limits=None):
        self.event = SequenceCancellation()
        self.budget = ExecutionBudget(limits or ExecutionLimits(max_seconds=180), cancel_event=self.event)
        self.timer = Timer(self.budget.limits.max_seconds, self._expire)
        self.timer.daemon = True
        self.steps = ()
        self.index = 0
        self.results = []
        self.responses = []
        self.original_message = "Composed request"
        self.completed = []
        self.waiting = None
        self.arguments = None
        self.missing = ()
        self.last_response = ""
        self.closed = False
        self.requires_optin = True
        self.timer.start()

    def _expire(self):
        self.event.set()
        if self.waiting is not None:
            self.results.clear()
            self.responses.clear()
            self.arguments = None

    def close(self):
        self.timer.cancel()
        self.event.set()
        self.results.clear()
        self.responses.clear()
        self.arguments = None
        self.waiting = None
        self.last_response = ""
        self.closed = True

    def summary(self, reason):
        text = f"Completed {len(self.completed)} of {len(self.steps)} steps. "
        if self.completed:
            text += "Completed tools: " + ", ".join(self.completed) + ". "
        if self.index < len(self.steps):
            text += "Remaining tools: " + ", ".join(step.tool for step in self.steps[self.index:]) + ". "
        text += reason
        self.close()
        return text

    def interpretation_question(self):
        # An intermediate summary is content for a later host action, not a
        # request for the interpretation-only model to perform that action.
        consumed = any(binding.step == self.index and binding.path == ("$response",)
                       for step in self.steps[self.index + 1:] for binding in step.bindings.values())
        if consumed:
            subject = re.split(r"\b(?:and\s+(?:then\s+)?|then\s+)(?:save|write|create|append)\b",
                               self.original_message, maxsplit=1, flags=re.I)[0].strip(' ,.')
            return "Summarise the returned observations for this question: " + subject + ". Return factual summary content only."
        return self.original_message

    def resolve_arguments(self, resolve):
        self.budget.check()
        step = self.steps[self.index]
        intent = resolve(step.tool)
        if intent is None or intent.input_schema is None:
            raise ValueError("The selected tool is no longer available.")
        if self.arguments is None:
            self.arguments = deepcopy(step.arguments)
            for name, source in step.bindings.items():
                if source.path == ("$response",):
                    if type(source.step) is not int or not 0 <= source.step < self.index:
                        raise ValueError("Invalid response binding.")
                    self.arguments[name] = self.responses[source.step]
                else:
                    self.arguments[name] = _bound_value(source, self.results, self.index)
        return validate_arguments(compile_input_schema(intent.input_schema), self.arguments)

    def supply(self, message):
        if len(message) > 4000:
            raise ValueError("The clarification is too long.")
        try:
            patch = json.loads(message)
        except ValueError:
            if len(self.missing) != 1:
                raise ValueError("Supply the missing values as a JSON object.") from None
            patch = {self.missing[0]: message}
        if not isinstance(patch, dict):
            if len(self.missing) != 1:
                raise ValueError("Supply the missing values as a JSON object.")
            patch = {self.missing[0]: patch}
        if not patch or set(patch) - set(self.missing):
            raise ValueError("Only the requested missing fields can be supplied.")
        self.arguments.update(patch)
        self.waiting = None

    def observe(self, reply):
        outcome = reply.tool_result
        if outcome is None:
            return self.summary("The step did not report a verified outcome. Nothing was retried.")
        if not outcome.success:
            self.budget.record_failure()
            return self.summary("The next step failed or was denied. Nothing was retried.")
        self.completed.append(self.steps[self.index].tool)
        self.last_response = reply.response_text or ""
        self.index += 1
        self.waiting = None
        # Account for both retained binding data and presentation context.
        binding_data = _listing_binding_data(outcome, self.original_message)
        encoded = json.dumps(binding_data, ensure_ascii=False, allow_nan=False)
        self.budget.retain(encoded)
        self.budget.retain(self.last_response)
        self.results.append(json.loads(encoded))
        self.responses.append(self.last_response)
        self.arguments = None
        self.waiting = None
        payload = binding_data.get("structuredContent", binding_data) if isinstance(binding_data, dict) else None
        if isinstance(payload, dict) and payload.get("kind") == "filesystem_search" and self.index < len(self.steps):
            matches = payload.get("matches")
            if isinstance(matches, list) and not matches:
                return self.summary("No matching file was found. Please give a more specific filename or folder.")
            if isinstance(matches, list) and (len(matches) > 1 or payload.get("partial") or payload.get("truncated")):
                return self.summary("The file search is ambiguous or incomplete. Please narrow the filename or folder before reading a file.")
        return None
