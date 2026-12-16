import json
import os

import requests
from requests.exceptions import Timeout

from ai.providers.cancellable import CancellationScope, run_cancellable
from ai.providers.telemetry import ProviderMetricsCollector
from ai.providers.completion import CompletionState
from ai.providers.generation import emit_visible_text
from utils.model_activity import ModelActivity

_model_cache = None
_model_generation = 0


def _get_float_env(name, default):
    value = os.getenv(name)
    if value is None:
        return default

    try:
        return float(value)
    except ValueError:
        return default


def get_base_url():
    return os.getenv(
        "CODA_LLAMACPP_BASE_URL",
        "http://localhost:8080",
    ).rstrip("/")


def get_configured_model():
    return os.getenv("CODA_LLAMACPP_MODEL", "").strip()


def get_timeout_seconds():
    return _get_float_env("CODA_LLM_TIMEOUT", 45.0)


def reload_config():
    global _model_cache, _model_generation
    _model_generation += 1
    _model_cache = None


def get_model(http_client=requests):
    global _model_cache
    generation = _model_generation

    configured_model = get_configured_model()
    if configured_model:
        return configured_model, None

    if _model_cache:
        return _model_cache, None

    try:
        response = http_client.get(
            f"{get_base_url()}/v1/models",
            timeout=min(get_timeout_seconds(), 10),
        )
        response.raise_for_status()
        models = response.json().get("data", [])
    except Exception as exc:
        return None, (
            "Could not fetch llama.cpp model information automatically. "
            "Set CODA_LLAMACPP_MODEL explicitly. "
            f"Details: {exc}"
        )

    if not models:
        return None, (
            "No model was reported by the configured llama.cpp server."
        )

    model = models[0].get("id")
    if not model:
        return None, "llama.cpp returned a model without a usable id."

    if generation != _model_generation:
        return None, "Local model configuration changed during model discovery."
    _model_cache = model
    return model, None


def describe():
    model, error = get_model()

    if error:
        return f"llamacpp (model resolution failed: {error})"

    return f"llamacpp (model: {model})"


def _generate_stream(
    http_client,
    base_url,
    model,
    messages,
    timeout_seconds,
    cancel_event,
    scope,
    collector=None,
    options=None,
):
    completion = CompletionState(options)
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Request cancelled.")
    payload = {
        "model": model, "messages": messages, "stream": True,
        "stream_options": {"include_usage": True},
    }
    if options is not None and options.thinking is not None and os.getenv(
        "CODA_LLAMACPP_THINKING_CONTROL", "true",
    ).strip().lower() in ("true", "1", "yes", "on"):
        payload["chat_template_kwargs"] = {"enable_thinking": options.thinking}
    if options is not None and (options.json_output or options.response_schema is not None):
        payload["response_format"] = {"type": "json_object"}
        if options.response_schema is not None:
            payload["response_format"]["schema"] = options.response_schema
    if options is not None and options.max_tokens is not None:
        payload["max_tokens"] = options.max_tokens
    with ModelActivity(
        'LLM llama.cpp', 'waiting for server (may include model loading and prompt processing)',
        cancel_event=cancel_event,
    ) as activity, http_client.post(
        f"{base_url}/v1/chat/completions",
        json=payload,
        timeout=timeout_seconds,
        stream=True,
    ) as response:
        close_response = scope.add(response.close)
        response.raise_for_status()
        response.encoding = "utf-8"

        response_parts = []

        try:
            for line in response.iter_lines(decode_unicode=True, chunk_size=1):
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("Request cancelled.")

                if not line:
                    continue

                # SSE comments keep a connection alive while a model loads or
                # processes its prompt. They carry no generated JSON content.
                if line.startswith(":") or line.split(":", 1)[0] in ("event", "id", "retry"):
                    continue
                if line.startswith("data:"):
                    line = line[5:]
                    if line.startswith(" "):
                        line = line[1:]
                if not line.strip():
                    continue

                if line == "[DONE]":
                    completion.terminal = True
                    break

                try:
                    response_json = json.loads(line)
                except (ValueError, TypeError):
                    raise ValueError("llama.cpp returned invalid JSON stream data.") from None
                if not isinstance(response_json, dict):
                    raise ValueError("llama.cpp returned invalid JSON stream data.")
                if response_json.get("error") is not None:
                    raise ValueError("llama.cpp reported a streaming error.")
                completion.observe_openai(response_json)
                activity.finish('first server event received')
                if collector is not None:
                    collector.observe_openai_chunk(response_json)

                choices = response_json.get("choices", [])
                if not choices:
                    continue

                delta = choices[0].get("delta", {})
                content = delta.get("content")

                if content:
                    if collector is not None:
                        collector.observe_content(content)
                    response_parts.append(content)
                    emit_visible_text(options, content, cancel_event)

            completion.validate()
            return "".join(response_parts), None
        finally:
            close_response()


def _generate_request(messages, cancel_event, http_client, scope, collector=None, options=None):
    model, error = get_model(http_client)

    if error:
        return None, error

    if collector is not None:
        collector.model = model

    timeout_seconds = get_timeout_seconds()

    try:
        result = _generate_stream(
            http_client,
            get_base_url(),
            model,
            messages,
            timeout_seconds,
            cancel_event,
            scope,
            collector,
            options,
        )
    except InterruptedError:
        return None, "Request cancelled."
    except Timeout:
        return None, (
            f"llama.cpp timed out after {timeout_seconds} seconds."
        )
    except Exception as exc:
        return None, str(exc)

    assistant_message, provider_error = result

    if provider_error:
        return None, provider_error

    return (assistant_message or "").strip(), None


def generate_with_metadata(messages, cancel_event=None, *, options=None):
    from runtime.model_warmup import wait_for_llm
    if not wait_for_llm('llamacpp', cancel_event):
        return ProviderMetricsCollector().finish(error="Request cancelled.")
    session = requests.Session()
    scope = CancellationScope()
    collector = ProviderMetricsCollector()
    close_session = scope.add(session.close)

    timeout_seconds = get_timeout_seconds() + 10

    try:
        response, error = run_cancellable(
            lambda: _generate_request(
                messages,
                cancel_event,
                session,
                scope,
                collector,
                options,
            ),
            cancel_event,
            timeout_seconds,
            "llama.cpp request timed out.",
            on_abandon=scope.cancel,
        )
        return collector.finish(response=response, error=error)
    except InterruptedError:
        return collector.finish(error="Request cancelled.")
    except Exception as exc:
        return collector.finish(error=str(exc))
    finally:
        close_session()


def generate(messages, cancel_event=None, *, options=None):
    result = generate_with_metadata(messages, cancel_event=cancel_event, options=options)
    return result.response, result.error


def warmup(cancel_event):
    from ai.providers.prewarm import warm_local
    import sys
    return warm_local(sys.modules[__name__], 'llamacpp', cancel_event)
