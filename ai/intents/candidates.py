"""Deterministic host shortlisting; no embeddings or extra capability cache."""
import re
from ai.intents.registry import IntentRegistry

_STOP = frozenset("a an the please can could would you me my to for and then this that it".split())


def shortlist(message, registry, limit=32):
    intents = registry.all()
    if len(intents) <= limit:
        return registry
    words = set(re.findall(r"[a-z0-9]+", message.lower())) - _STOP
    ranked = []
    for index, intent in enumerate(intents):
        names = set(re.findall(r"[a-z0-9]+", " ".join((intent.name, *intent.aliases)).lower()))
        description = set(re.findall(r"[a-z0-9]+", intent.description[:240].lower()))
        score = 3 * len(words & names) + len(words & description)
        if score:
            ranked.append((-score, index, intent))
    ranked.sort(key=lambda item: (item[0], item[1]))
    if not ranked or len(ranked) > limit and ranked[limit - 1][0] == ranked[limit][0]:
        raise ValueError("Please narrow which tool or capability you want.")
    selected = IntentRegistry()
    for _, _, intent in ranked[:limit]:
        selected.register(intent)
    return selected
