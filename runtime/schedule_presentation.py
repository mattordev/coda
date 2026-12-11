"""Human-readable scheduler speech alongside exact visible inspection data."""
from dataclasses import dataclass
from datetime import datetime, UTC
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from ai.privacy.sanitizer import sanitize_text
from runtime.schedule_store import ScheduleStore


@dataclass(frozen=True)
class ScheduleReply:
    text: str
    speech_text: str


def action_words(name):
    return sanitize_text(name.replace('-', ' ').replace('_', ' '))


def spoken_due(due):
    """Speak in the operator's default zone without an unnecessary zone label."""
    zone = None
    configured = os.getenv('CODA_SCHEDULE_TIMEZONE')
    if configured:
        try:
            zone = ZoneInfo(configured)
        except (KeyError, ValueError):
            pass  # History remains readable if the optional setting is invalid.
    local = datetime.fromtimestamp(due, UTC).astimezone(zone)
    hour = local.hour % 12 or 12
    minutes = f':{local.minute:02}' if local.minute else ''
    period = 'AM' if local.hour < 12 else 'PM'
    return f'{local.day} {local:%B %Y} at {hour}{minutes} {period}'


def rows_display(rows, tasks, view):
    """Show readable records; exact machine data is available with --json."""
    if not rows:
        return 'No schedule records.'
    metadata = {task['id']: task for task in tasks}
    heading = 'Scheduled tasks' if view == 'list' else 'Schedule history' if view == 'history' else 'Pending schedule results'
    parts = [f'{heading} ({len(rows)}):']
    for number, row in enumerate(rows, 1):
        key = row.get('task_id', row.get('id'))
        task = metadata.get(key, {})
        name = action_words(task['action']) if task.get('action') else 'Scheduled task'
        state = str(row.get('state', row.get('status', 'recorded'))).replace('_', ' ')
        parts.append(f'{number}. {name}: {state}')
        if row.get('due') is not None:
            zone = task.get('timezone', 'UTC')
            local = datetime.fromtimestamp(row['due'], UTC).astimezone(ZoneInfo(zone))
            parts.append(f'   Scheduled for: {local.day} {local:%B %Y at %H:%M:%S} {zone}')
        elif view == 'list':
            parts.append('   No remaining run.')
        if row.get('interval') is not None:
            parts.append(f"   Repeat interval: {row['interval']} seconds")
        parts.append(f'   Task ID: {key}')
    return '\n'.join(parts)


def rows_speech(rows, tasks, view):
    if not rows:
        return 'No schedule records.'
    metadata = {task['id']: task for task in tasks}
    parts = [f'{len(rows)} scheduled ' + ('task' if view == 'list' else 'result')
             + ('.' if len(rows) == 1 else 's.')]
    for row in rows[:3]:
        task = metadata.get(row.get('task_id', row.get('id')), {})
        name = action_words(task['action']) if task.get('action') else 'A scheduled task'
        state = str(row.get('state', row.get('status', 'recorded'))).replace('_', ' ')
        due = row.get('due')
        timing = f" on {spoken_due(due)}" if due is not None else ''
        if view == 'list' and due is None and state == 'active':
            parts.append(f'{name} has no remaining run.')
        else:
            parts.append(f'{name} {state}{timing}.')
    if len(rows) > 3:
        parts.append('The remaining records are shown on screen.')
    return ' '.join(parts)


def completion_speech(notice, policy_path):
    state = str(notice['state']).replace('_', ' ')
    fallback = f'A scheduled task {state}. You can ask for schedule history.'
    if policy_path is None:
        return fallback
    try:
        tasks = ScheduleStore.inspect(Path(policy_path).with_suffix('.schedules.sqlite'), 'tasks')
        task = next((row for row in tasks if row['id'] == notice['id']), None)
        if task is not None:
            return f"Scheduled action {action_words(task['action'])} {state}. You can ask for schedule history."
    except (OSError, ValueError, sqlite3.Error):
        pass
    return fallback
