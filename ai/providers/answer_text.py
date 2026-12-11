"""Keep unsupported model tool protocols out of human-facing text streams."""
import json
import re

from ai.providers.completion import UNSUPPORTED_COMPLETION_ERROR


_MARKERS = ('<|tool_call_start|>', '<|tool_call_end|>', '<tool_call>', '</tool_call>')


_JSON_FENCE = re.compile(r"^```(?:json)?[ \t]*\r?\n", re.IGNORECASE)
_MAX_STRUCTURED_PREFIX = 65536


class UnsupportedToolOutput(ValueError):
    """A model proposed an unsupported tool protocol instead of answer text."""


class AnswerTextGuard:
    """Hold only possible marker suffixes, including markers split across deltas."""

    def __init__(self, emit):
        self._emit = emit
        self._pending = ''
        self.failed = False
        self._leading = ''
        self._inspect_leading = True

    def validate(self, text):
        if self.failed or any(marker in text.casefold() for marker in _MARKERS):
            self.failed = True
            raise UnsupportedToolOutput(UNSUPPORTED_COMPLETION_ERROR)

    def feed(self, text):
        if self._inspect_leading:
            self._leading += text
            candidate = self._leading.lstrip()
            fence = _JSON_FENCE.match(candidate)
            payload = candidate[fence.end():].lstrip() if fence else candidate
            fence_prefix = candidate.casefold().rstrip(' \t\r')
            could_be_json = (not candidate or payload.startswith('{')
                             or (fence and not payload)
                             or any(start.startswith(fence_prefix) for start in ('```json', '```')))
            if could_be_json:
                if len(self._leading) <= _MAX_STRUCTURED_PREFIX:
                    return
                if payload.startswith('{'):
                    self.failed = True
                    raise UnsupportedToolOutput(UNSUPPORTED_COMPLETION_ERROR)
            text, self._leading = self._leading, ''
            self._inspect_leading = False
        self._feed_markers(text)

    def _feed_markers(self, text):
        text = self._pending + text
        self.validate(text)
        lowered = text.casefold()
        hold = max((length for length in range(1, min(len(text), max(map(len, _MARKERS)) - 1) + 1)
                    if any(marker.startswith(lowered[-length:]) for marker in _MARKERS)), default=0)
        self._pending = text[-hold:] if hold else ''
        visible = text[:-hold] if hold else text
        if visible:
            self._emit(visible)

    def finish(self):
        if self._leading:
            text, self._leading = self._leading, ''
            candidate = text.lstrip()
            fence = _JSON_FENCE.match(candidate)
            if fence:
                candidate = candidate[fence.end():].lstrip()
            if candidate.startswith('{'):
                try:
                    payload, _ = json.JSONDecoder().raw_decode(candidate)
                except (ValueError, RecursionError):
                    payload = None
                if isinstance(payload, dict) and (
                    (isinstance(payload.get('tool'), str) and isinstance(payload.get('arguments'), dict))
                    or isinstance(payload.get('tool_calls'), list)
                ):
                    self.failed = True
                    raise UnsupportedToolOutput(UNSUPPORTED_COMPLETION_ERROR)
            self._feed_markers(text)
        # A truncated control token is not a readable answer either. A bare
        # '<' remains valid prose/code and must not be dropped.
        if self.failed or self._pending.casefold().startswith(('<|', '<tool', '</tool')):
            self.failed = True
            raise UnsupportedToolOutput(UNSUPPORTED_COMPLETION_ERROR)
        if self._pending:
            self._emit(self._pending)
            self._pending = ''
