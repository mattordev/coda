"""Host-owned limits for a future sequential composition runner.

This module never dispatches a tool or grants execution permission.
"""
from dataclasses import dataclass
from math import isfinite
from time import monotonic


class BudgetExceeded(RuntimeError):
    """A request must stop; callers must not turn this into a retry."""


@dataclass(frozen=True)
class ExecutionLimits:
    max_steps: int = 8
    max_seconds: float = 60
    max_output_chars: int = 12000
    max_retries: int = 1
    max_failures: int = 2

    def __post_init__(self):
        for name in ("max_steps", "max_output_chars", "max_failures"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError("Execution limits must be positive integers.")
        if type(self.max_retries) is not int or self.max_retries < 0:
            raise ValueError("Retry limit must be a nonnegative integer.")
        if (isinstance(self.max_seconds, bool) or not isinstance(self.max_seconds, (int, float))
                or not isfinite(self.max_seconds) or self.max_seconds <= 0):
            raise ValueError("Duration must be finite and positive.")


class ExecutionBudget:
    def __init__(self, limits=None, *, cancel_event=None, clock=monotonic):
        self.limits = limits if limits is not None else ExecutionLimits()
        if not isinstance(self.limits, ExecutionLimits):
            raise ValueError("Expected host execution limits.")
        self.cancel_event = cancel_event
        self.clock = clock
        self.deadline = clock() + self.limits.max_seconds
        self.steps = 0
        self.output_chars = 0
        self.failures = 0
        self.retries = 0

    def check(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise BudgetExceeded("Request cancelled.")
        if self.clock() >= self.deadline:
            raise BudgetExceeded("Request duration limit reached.")
        if self.failures >= self.limits.max_failures:
            raise BudgetExceeded("Repeated failure limit reached.")

    def begin_step(self):
        self.check()
        if self.steps >= self.limits.max_steps:
            raise BudgetExceeded("Request step limit reached.")
        self.steps += 1

    def retain(self, text):
        self.check()
        if not isinstance(text, str):
            raise ValueError("Retained output must be text.")
        if len(text) > self.limits.max_output_chars - self.output_chars:
            raise BudgetExceeded("Retained output limit reached.")
        self.output_chars += len(text)
        return text

    def record_failure(self):
        self.failures += 1

    def reserve_retry(self, *, safe_read=False, outcome_known=False, error_code=None):
        self.check()
        # Unknown outcomes, mutations, permission/schema errors are never replayed.
        if (safe_read is not True or outcome_known is not True
                or error_code not in {"connection_error", "rate_limited"}
                or self.retries >= self.limits.max_retries):
            return False
        if self.steps >= self.limits.max_steps:
            return False
        self.retries += 1
        return True
