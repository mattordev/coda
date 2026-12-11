"""Bounded one-off schedule proposals; models extract literals, hosts resolve time."""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, UTC
import os
import re
import sqlite3
from zoneinfo import ZoneInfo

from ai.intents.models import Intent
from runtime.schedule_commands import configured_policy_path, schedule_proposal
from runtime.system_policy import load_system_policy


INTENT_NAME = 'schedule_action'
_NUMBERS = {word: index for index, word in enumerate(
    'zero one two three four five six seven eight nine ten eleven twelve'.split())}
_RELATIVE = r'in (\d{1,6}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (seconds?|minutes?|hours?|days?)'
_UNSUPPORTED = re.compile(
    r'\b(?:every|everyday|each|daily|weekly|monthly|yearly|hourly|nightly|weekdays?|'
    r'weekends?|recurr\w*|repeat\w*|then)\b|\band (?:run|check|execute|schedule|delete|save)\b', re.I)


class ScheduleLanguageError(ValueError):
    """An operator-readable error authored by the host, never by a provider."""


@dataclass(frozen=True)
class ScheduleDraft:
    policy: object
    fingerprint: str
    original: str
    reference: float
    fields: dict
    missing: str


def _policy():
    path = configured_policy_path()
    if path is None:
        raise ScheduleLanguageError('Scheduling is disabled.')
    policy = load_system_policy(path)
    if not policy.enabled:
        raise ScheduleLanguageError('Scheduling is disabled.')
    names = tuple(action.name for action in policy.actions if action.scheduled)
    if not names:
        raise ScheduleLanguageError('No actions are approved for scheduling.')
    return path, policy, names


def scheduling_intent():
    """Advertise only current grants through the existing classifier catalogue."""
    try:
        _path, _current, names = _policy()
    except (OSError, ValueError):
        return None
    return Intent(INTENT_NAME,
        'Propose a one-off future run of an approved action. Extract the action ID and '
        'the exact time wording from the message into when; do not calculate a date. '
        'Ask for missing values. Not general reminders or recurring/multi-step tasks.',
        aliases=('schedule',), input_schema={
            'type': 'object', 'properties': {
                'action': {'type': ['string', 'null'], 'enum': [*names, None]},
                'when': {'type': ['string', 'null'], 'minLength': 1, 'maxLength': 200},
                'timezone': {'type': ['string', 'null'], 'minLength': 1, 'maxLength': 128},
            }, 'additionalProperties': False,
        })


def _action_name(text, names):
    if text.casefold() in names:
        return text.casefold()
    compact = re.sub(r'[-_\s]', '', text.casefold())
    matches = [name for name in names if re.sub(r'[-_]', '', name) == compact]
    return matches[0] if len(matches) == 1 else None


def _ambiguous_reference(message, names, chosen=None):
    """A classifier must not break a collision in an operator's spoken names."""
    groups = {}
    for name in names:
        groups.setdefault(re.sub(r'[-_]', '', name), []).append(name)
    for group in groups.values():
        if len(group) < 2:
            continue
        explicit = [name for name in group if re.search(
            r'(?<![\w-])' + re.escape(name) + r'(?![\w-])', message, re.I)]
        if len(explicit) > 1 or explicit and chosen is not None and chosen not in explicit:
            return True
        if explicit:
            continue  # An exact configured ID is an explicit disambiguation.
        words = re.split(r'[-_]+', group[0])
        if re.search(r'\b' + r'\s+'.join(map(re.escape, words)) + r'\b', message, re.I):
            return True
    return False


def deterministic_fields(message):
    """Only explicit supported request templates bypass model classification."""
    if len(message) > 1000:
        return None
    text = message.strip().rstrip('.!?')
    match = re.fullmatch(r'(?:please )?(?:run|check|schedule)(?: action)? (.+?) '
                         r'((?:in|at|on|today|tomorrow) .+)', text, re.I)
    if match:
        fields = {'action_words': match[1], 'when': match[2]}
    else:
        match = re.fullmatch(r'(' + _RELATIVE + r'),? (?:please )?(?:run|check)(?: action)? (.+)', text, re.I)
        if match is None:
            return None
        fields = {'action_words': match[4], 'when': match[1]}
    try:
        _path, _current, names = _policy()
    except (OSError, ValueError):
        return fields  # Let the host explain disabled/missing permissions.
    if _action_name(fields['action_words'], names) is not None:
        return fields
    if _ambiguous_reference(fields['action_words'], names):
        return fields
    return None  # Descriptive action wording belongs to the existing classifier.


def is_schedule_request(message):
    return bool(re.match(r'^(?:please )?(?:(?:can|could|would) you (?:please )?)?'
                         r'(?:schedule\b|arrange\b)', message, re.I))


def _time_fields(when, supplied_zone, reference):
    when = when.strip().rstrip('.!?')
    match = re.search(r'\s+(UTC|[A-Za-z_]+/[A-Za-z0-9_+/-]+)$', when)
    if match:
        if supplied_zone is not None and supplied_zone != match[1]:
            raise ScheduleLanguageError('The requested timezones disagree. Please choose one.')
        supplied_zone, when = match[1], when[:match.start()]
    relative = re.fullmatch(_RELATIVE, when, re.I)
    zone = supplied_zone or os.getenv('CODA_SCHEDULE_TIMEZONE') or ('UTC' if relative else None)
    if zone is None:
        return None
    ZoneInfo(zone)
    if relative:
        number = relative[1].lower()
        amount = int(number) if number.isdecimal() else _NUMBERS[number]
        seconds = amount * {'second': 1, 'minute': 60, 'hour': 3600, 'day': 86400}[relative[2].lower().rstrip('s')]
        if not 1 <= seconds <= 366 * 86400:
            raise ScheduleLanguageError('Choose a delay between one second and 366 days.')
        local = datetime.fromtimestamp(reference + seconds, UTC).astimezone(ZoneInfo(zone))
        return {'local_time': local.isoformat(timespec='seconds'), 'timezone': zone}
    text = re.sub(r'^(?:at|on)\s+', '', when, flags=re.I)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?', text):
        return {'local_time': text, 'timezone': zone}
    clock = re.fullmatch(r'(?:(today|tomorrow)(?: at)? )?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?', text, re.I)
    if clock is None:
        raise ScheduleLanguageError('Use a one-off time such as in five minutes, tomorrow at 9 AM, or an ISO date and time.')
    hour, minute = int(clock[2]), int(clock[3] or 0)
    period = clock[4]
    if period:
        if not 1 <= hour <= 12:
            raise ScheduleLanguageError('Check the hour and AM or PM.')
        hour = hour % 12 + (12 if period.lower() == 'pm' else 0)
    elif clock[3] is None:
        raise ScheduleLanguageError('Specify AM or PM, or use a 24-hour time such as 09:00.')
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ScheduleLanguageError('Check the requested hour and minutes.')
    day = datetime.fromtimestamp(reference, UTC).astimezone(ZoneInfo(zone)).date()
    if clock[1] and clock[1].lower() == 'tomorrow':
        day += timedelta(days=1)
    return {'local_time': f'{day.isoformat()}T{hour:02}:{minute:02}', 'timezone': zone}


def propose_natural_schedule(message, fields, *, reference, draft=None, cancel_event=None):
    """Return (reply, confirmation callback, clarification draft), never save here."""
    if cancel_event is not None and cancel_event.is_set():
        return 'Action cancelled.', None, None
    try:
        if not isinstance(fields, dict):
            raise ScheduleLanguageError('The schedule fields are invalid. Please give the action and time again.')
        fields = {key: value for key, value in fields.items() if value is not None}
        if (set(fields) - {'action', 'action_words', 'when', 'timezone'}
                or any(not isinstance(value, str) or len(value) > 1000 for value in fields.values())):
            raise ScheduleLanguageError('The schedule fields are invalid. Please give the action and time again.')
        path, policy, names = _policy()
        if draft is not None and (path != draft.policy or policy.fingerprint != draft.fingerprint):
            raise ScheduleLanguageError('The scheduling policy changed. Please request the schedule again.')
        if len(message) > 1000:
            raise ScheduleLanguageError('Only one-off schedules for a single approved action are supported here.')
        action = fields.get('action')
        if fields.get('action_words'):
            action = _action_name(fields['action_words'], names)
        if _ambiguous_reference(message, names, action):
            action = None
        if action is not None and action not in names:
            raise ScheduleLanguageError('That action is not approved for scheduling.')
        wording = message
        if action is not None:
            # Frequency words inside an approved label describe its identity,
            # not the requested schedule (for example, daily-backup once).
            label = r'(?<![\w-])' + r'[-_\s]+'.join(map(re.escape, re.split(r'[-_]+', action))) + r'(?![\w-])'
            wording = re.sub(label, 'approved action', wording, flags=re.I)
        if _UNSUPPORTED.search(wording):
            raise ScheduleLanguageError('Only one-off schedules for a single approved action are supported here.')
        when, timezone = fields.get('when'), fields.get('timezone')
        if when is not None and (not isinstance(when, str) or when.casefold() not in message.casefold()):
            raise ScheduleLanguageError('The proposed time did not come from your request. Please give the time again.')
        if timezone is not None and timezone.casefold() not in message.casefold():
            raise ScheduleLanguageError('Please explicitly choose the timezone for this schedule.')
        fields = {key: value for key, value in {'action': action, 'when': when, 'timezone': timezone}.items()
                  if value is not None}
        missing = 'action' if action is None else 'when' if not when else None
        timing = _time_fields(when, timezone, reference) if missing is None else None
        if missing is None and timing is None:
            missing = 'timezone'
        if missing:
            questions = {
                'action': 'Which approved action should I schedule? Available actions: ' + ', '.join(names[:5]) + '.',
                'when': 'When should I run that action? Give a one-off time, such as in five minutes.',
                'timezone': 'Which timezone should I use? For example, Europe/London or UTC.',
            }
            return questions[missing], None, ScheduleDraft(path, policy.fingerprint, message, reference, fields, missing)
        reply, confirm = schedule_proposal(path, {'action': action, **timing})
        if cancel_event is not None and cancel_event.is_set():
            return 'Action cancelled.', None, None
        return reply, confirm, None
    except (OSError, ValueError, KeyError, OverflowError, sqlite3.Error) as exc:
        # Domain validation errors are host-authored; never echo model payloads.
        from runtime.schedule_time import ScheduleTimeError
        if isinstance(exc, (ScheduleTimeError, ScheduleLanguageError)):
            return str(exc), None, None
        return 'Could not prepare that schedule. Check the approved action, one-off time and timezone.', None, None


def continue_schedule(draft, answer, *, cancel_event=None):
    """A clarification grants no authority and cannot revive an older approval."""
    text = answer.strip().rstrip('.!?')
    fields = dict(draft.fields)
    if draft.missing == 'action':
        try:
            _path, _current, names = _policy()
        except (OSError, ValueError):
            return None
        action = _action_name(text, names)
        if action is None:
            return None
        fields['action'] = action
    elif draft.missing == 'timezone':
        if not re.fullmatch(r'UTC|[A-Za-z_]+/[A-Za-z0-9_+/-]+', text):
            return None
        fields['timezone'] = text
    else:
        if not re.match(r'^(?:in |at |on |today |tomorrow |\d)', text, re.I):
            return None
        fields['when'] = text
    original = draft.original + '\n' + text
    return propose_natural_schedule(original, fields, reference=draft.reference,
                                    draft=replace(draft, original=original), cancel_event=cancel_event)
