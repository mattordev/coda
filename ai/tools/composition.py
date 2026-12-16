"""Sequential host execution primitives; no model or permission authority.

Callers supply current intent resolution and dispatch through existing policy
and approval boundaries. This is not yet exposed by the conversational router.
"""
from copy import deepcopy
from dataclasses import dataclass, field
import json

from ai.intents.models import IntentRequest
from ai.tools.execution_budget import BudgetExceeded
from ai.tools.models import ToolResult
from ai.tools.validation import compile_input_schema, validate_arguments


@dataclass(frozen=True)
class ResultBinding:
    step: int
    path: tuple = ()


@dataclass(frozen=True)
class SequenceStep:
    tool: str
    arguments: dict = field(default_factory=dict)
    bindings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SequenceOutcome:
    completed: tuple
    results: tuple
    stopped_at: int | None
    reason: str

    def summary(self):
        count = len(self.completed)
        if self.stopped_at is None:
            return f"Completed {count} steps."
        return f"Completed {count} steps. Stopped while processing step {self.stopped_at + 1}: {self.reason}"


def _bound_value(binding, results, index):
    if (not isinstance(binding, ResultBinding) or type(binding.step) is not int
            or not 0 <= binding.step < index or binding.step >= len(results)
            or not isinstance(binding.path, tuple) or len(binding.path) > 16):
        raise ValueError("Invalid result binding.")
    value = results[binding.step]
    if binding.path == ("$file",):
        payload = value.get("structuredContent", value) if isinstance(value, dict) else None
        if (not isinstance(payload, dict) or payload.get("kind") != "filesystem_search"
                or payload.get("partial") or payload.get("truncated")
                or not isinstance(payload.get("matches"), list) or len(payload["matches"]) != 1):
            raise ValueError("A unique complete file-search result is required.")
        entry = payload["matches"][0]
        if not isinstance(entry, dict) or entry.get("type") != "file" or not isinstance(entry.get("path"), str):
            raise ValueError("The file-search result has no usable path.")
        return entry["path"]
    for key in binding.path:
        if isinstance(value, dict) and isinstance(key, str):
            value = value[key]
        elif isinstance(value, list) and type(key) is int and 0 <= key < len(value):
            value = value[key]
        else:
            raise ValueError("Result binding path is unavailable.")
    return deepcopy(value)


class SequenceRunner:
    def __init__(self, resolve_intent, dispatch, budget, *, progress=None):
        self.resolve_intent = resolve_intent
        self.dispatch = dispatch
        self.budget = budget
        self.progress = progress

    def _report(self, stage, index):
        if self.progress is not None:
            try:
                self.progress(stage, index)
            except Exception:
                pass  # Presentation cannot change an execution outcome.

    def run(self, steps):
        completed, results = [], []
        if not isinstance(steps, (tuple, list)) or len(steps) > self.budget.limits.max_steps:
            return SequenceOutcome((), (), 0, "The sequence exceeds its step limit.")
        for index, step in enumerate(steps):
            try:
                self.budget.begin_step()
                if not isinstance(step, SequenceStep) or not isinstance(step.tool, str):
                    raise ValueError("Invalid sequence step.")
                if not isinstance(step.arguments, dict) or not isinstance(step.bindings, dict):
                    raise ValueError("Invalid sequence arguments.")
                # Tool names are plan literals, never derived from prior tool data.
                intent = self.resolve_intent(step.tool)
                if intent is None or intent.name != step.tool or intent.input_schema is None:
                    raise ValueError("The selected capability is unavailable.")
                arguments = deepcopy(step.arguments)
                for name, binding in step.bindings.items():
                    if not isinstance(name, str) or name in arguments:
                        raise ValueError("Ambiguous result binding.")
                    arguments[name] = _bound_value(binding, results, index)
                arguments = validate_arguments(compile_input_schema(intent.input_schema), arguments)
                self.budget.check()
                self._report("running", index)
                # Dispatch must apply current permissions and approval on EVERY call.
                result = self.dispatch(IntentRequest(intent, "Composed tool step", 1, arguments=arguments))
                if not isinstance(result, ToolResult):
                    return SequenceOutcome(tuple(completed), tuple(results), index, "Invalid tool result.")
                if not result.success:
                    self.budget.record_failure()
                    self._report("stopped", index)
                    return SequenceOutcome(tuple(completed), tuple(results), index,
                                           "The tool did not complete. No automatic retry was attempted.")
                completed.append(step.tool)
                self._report("completed", index)
                # Record completion before limits: a mutation may already have happened.
                encoded = json.dumps(result.data, ensure_ascii=False, allow_nan=False)
                self.budget.retain(encoded)
                results.append(json.loads(encoded))
            except BudgetExceeded as error:
                return SequenceOutcome(tuple(completed), tuple(results), index, str(error))
            except (ValueError, TypeError, KeyError, IndexError, RecursionError):
                return SequenceOutcome(tuple(completed), tuple(results), index,
                                       "Arguments or result bindings need clarification.")
            except Exception:
                # Dispatch could fail after a side effect: never replay it.
                return SequenceOutcome(tuple(completed), tuple(results), index,
                                       "The tool outcome is unknown. No automatic retry was attempted.")
        return SequenceOutcome(tuple(completed), tuple(results), None, "Completed.")
