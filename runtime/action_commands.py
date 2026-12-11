"""Interactive foreground execution of operator-defined local actions."""

from dataclasses import dataclass
from functools import partial
import re
from threading import Event

from ai.privacy.sanitizer import sanitize_text
from runtime.background_actions import BackgroundActions
from runtime.process_executor import execute_approved_action
from runtime.schedule_commands import configured_policy_path
from runtime.system_policy import load_system_policy

background_actions = BackgroundActions()
_SPOKEN_NUMBERS = {
    word: number for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(),
        1,
    )
}


def _execute(policy_path, fingerprint, name, background, stop, publish_metrics=None):
    try:
        if configured_policy_path() != policy_path:
            return "The execution policy location changed. Request the action again."
        policy = load_system_policy(policy_path)
        if policy.fingerprint != fingerprint:
            return "The execution policy changed. Request the action again."
        action = policy.action(name, background=background)
        outcome = execute_approved_action(
            action, policy.secrets, stop or Event(), publish_metrics=publish_metrics,
        )
    except (OSError, ValueError):
        return "The approved action could not run. Check the current system policy."
    state = outcome.state.replace("_", " ")
    lines = [f"Action {name} {state}."]
    if outcome.exit_code is not None:
        lines.append(f"Exit code: {outcome.exit_code}.")
    for label, output in (("Standard output", outcome.stdout), ("Standard error", outcome.stderr)):
        if output is None:
            lines.append(f"{label} unavailable.")
        elif output.text or output.dropped_bytes:
            text = sanitize_text(output.text)
            lines.append(f"{label}: {text[:2000]}")
            if len(text) > 2000 or output.dropped_bytes:
                lines.append(f"{label} was truncated.")
    return "\n".join(lines)


@dataclass(frozen=True)
class BackgroundSubmission:
    job_id: str
    number: int


def _start_background(work, stop):
    if stop is not None and stop.is_set():
        return "Action cancelled."
    try:
        key, number = background_actions.submit(work)
    except (ValueError, RuntimeError):
        return "No background action slot is available."
    return BackgroundSubmission(key, number)


def action_command(message):
    """Recognize explicit local action requests before model routing."""
    inspection = re.fullmatch(r"action inspect ([0-9a-f]{32})", message, re.IGNORECASE | re.ASCII)
    if inspection is not None:
        metrics = background_actions.inspect(inspection[1].lower())
        if metrics is None:
            return "No live resource readings for that background job.", None
        return (f"The background program has used {metrics['cpu_seconds']:.2f} CPU seconds "
                f"and uses {metrics['resident_bytes'] / 1024**2:.1f} MiB of resident memory."), None
    if message.casefold() == "action inspect" or message.casefold().startswith("action inspect "):
        return "Supply the background job ID returned by CODA.", None
    normalized = message.casefold()
    if normalized in ("action jobs", "show my background jobs"):
        return background_actions.list_jobs(), None
    numbered_job = re.fullmatch(r"(?:action )?(status|cancel) job ([0-9]{1,9}|[a-z]+)", normalized)
    if numbered_job:
        reference = numbered_job[2]
        number = int(reference) if reference.isdecimal() else _SPOKEN_NUMBERS.get(reference)
        if not number:
            return "Use the job number returned by CODA.", None
        operation = background_actions.status if numbered_job[1] == "status" else background_actions.cancel
        return operation(number), None
    if normalized in (
        "action status", "latest action status", "status of the last background action",
        "is the last background action still running", "did the last background action finish",
        "what did the last background action return", "what's my latest job doing",
    ):
        return background_actions.status(), None
    job = re.fullmatch(r"action (status|cancel)[\s,.]+([0-9a-f]{32})", message, re.IGNORECASE | re.ASCII)
    if job is not None:
        operation = background_actions.status if job[1].lower() == "status" else background_actions.cancel
        return operation(job[2].lower()), None
    if re.match(r"action (?:status|cancel)\b", message, re.IGNORECASE | re.ASCII):
        return "That job ID is invalid. Say action status for the latest background action.", None
    match = None
    if len(message) <= 128:
        match = re.fullmatch(r"run *action[ ,]*([a-z][a-z0-9_-]*(?: +[a-z0-9_-]+)*?)( in background)?",
                             message, re.IGNORECASE | re.ASCII)
    if match is None or len(match[1]) > 64:
        if re.match(r"run *action", message, re.IGNORECASE | re.ASCII):
            return "Supply one approved action name without additional arguments.", None
        return None
    name = match[1].lower()
    background = match[2] is not None
    try:
        path = configured_policy_path()
        if path is None:
            return "System execution is disabled.", None
        policy = load_system_policy(path)
        if not any(action.name == name for action in policy.actions):
            # Whisper can omit separators or turn a hyphen into a space.
            spoken_name = re.sub(r"[-_ ]", "", re.sub(r" +(?:dash|hyphen|underscore) +", "-", name))
            matches = [action.name for action in policy.actions
                       if re.sub(r"[-_]", "", action.name) == spoken_name]
            if len(matches) != 1:
                return "That action is unavailable or ambiguous. Use its configured name without additional arguments.", None
            name = matches[0]
        policy.action(name, background=background)
    except (OSError, ValueError):
        return "That action is unavailable under the current system policy.", None
    work = partial(_execute, path, policy.fingerprint, name, background)
    mode = " in the background" if background else ""
    confirm = partial(_start_background, work) if background else work
    return f"Run the approved action {name}{mode}? Say confirm or cancel.", confirm
