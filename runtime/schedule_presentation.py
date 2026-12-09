"""Human-readable scheduler speech alongside exact visible inspection data."""
from dataclasses import dataclass
from datetime import datetime, UTC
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


def spoken_due(due, timezone):
    local = datetime.fromtimestamp(due, UTC).astimezone(ZoneInfo(timezone))
    hour = local.hour % 12 or 12
    minutes = f':{local.minute:02}' if local.minute else ''
    period = 'AM' if local.hour < 12 else 'PM'
    return f'{local.day} {local:%B %Y} at {hour}{minutes} {period} {timezone}'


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
        timing = f" on {spoken_due(due, task.get('timezone', 'UTC'))}" if due is not None else ''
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
