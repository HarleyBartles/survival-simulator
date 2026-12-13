"""Short, read-only readiness checks for configured decision providers."""

import os

import httpx
from django.conf import settings

from world.decision import DecisionError
from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE, DecisionProviderCode, ProviderReadinessStatus


def hosted_jev_ready():
    route = os.environ.get("JEV_ROUTE", "openrouter")
    if route == "typesafe":
        return bool(os.environ.get("TYPESAFE_API_KEY") or os.environ.get("JEV_API_KEY"))
    if route == "openrouter":
        return bool(os.environ.get("OPENROUTER_API_KEY") or os.environ.get("JEV_API_KEY"))
    return False


def _result(state, *, version=None, model=None, loaded_context_tokens=None, action,
            fallback_ready=None):
    result = {
        "status": state.value,
        "version": version,
        "model": model,
        "expected_context_tokens": settings.SYSTEM_ONE_EXPECTED_CONTEXT_TOKENS,
        "output_reserve_tokens": settings.SYSTEM_ONE_OUTPUT_RESERVE_TOKENS,
        "action": action,
        "fallback_ready": hosted_jev_ready() if fallback_ready is None else fallback_ready,
    }
    if loaded_context_tokens is not None:
        result["loaded_context_tokens"] = loaded_context_tokens
    return result


def _read_json(client, method, base_url, path, *, body=None):
    response = client.request(method, f"{base_url}{path}", json=body)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("invalid provider response")
    return payload


def probe_system_one(*, base_url=None, model=None, transport=None):
    """Probe the exact calibrated profile without loading or invoking the model."""
    from world.systemone_context import verify_context_profile

    profile = SYSTEM_ONE_VERIFIED_PROFILE
    base_url = (base_url or settings.SYSTEM_ONE_OLLAMA_BASE_URL).rstrip("/")
    model = model or settings.SYSTEM_ONE_MODEL
    fallback_ready = hosted_jev_ready()
    if (model != profile.model
            or settings.SYSTEM_ONE_EXPECTED_CONTEXT_TOKENS != profile.context_tokens
            or settings.SYSTEM_ONE_OUTPUT_RESERVE_TOKENS != profile.output_reserve_tokens):
        return _result(
            ProviderReadinessStatus.UNSUPPORTED_VERSION, model=model,
            action="Configured System One model/context does not match the verified profile.",
            fallback_ready=fallback_ready,
        )

    timeout = httpx.Timeout(1.25)
    try:
        with httpx.Client(transport=transport, timeout=timeout, follow_redirects=False) as client:
            version_data = _read_json(client, "GET", base_url, "/api/version")
            version = version_data.get("version")
            if version != profile.server_version:
                return _result(
                    ProviderReadinessStatus.UNSUPPORTED_VERSION, version=version, model=model,
                    action=f"Install verified Ollama {profile.server_version} and restart the local server.",
                    fallback_ready=fallback_ready,
                )

            tags_data = _read_json(client, "GET", base_url, "/api/tags")
            tags = tags_data.get("models")
            if not isinstance(tags, list):
                raise ValueError("missing model catalog")
            installed = next((item for item in tags
                              if isinstance(item, dict) and item.get("name") == model), None)
            if installed is None:
                return _result(
                    ProviderReadinessStatus.MODEL_MISSING, version=version, model=model,
                    action=f"Install the verified local model {model}.", fallback_ready=fallback_ready,
                )

            show_data = _read_json(client, "POST", base_url, "/api/show", body={"model": model})
            model_info = show_data.get("model_info")
            template = model_info.get("tokenizer.chat_template.systemone") if isinstance(model_info, dict) else None
            verify_context_profile(
                model=installed.get("name"), model_digest=installed.get("digest"), template=template,
                context_tokens=show_data.get("serving_context_length"), version=version,
            )

            ps_data = _read_json(client, "GET", base_url, "/api/ps")
            loaded_models = ps_data.get("models")
            if not isinstance(loaded_models, list):
                raise ValueError("missing loaded model catalog")
            loaded = next((item for item in loaded_models
                           if isinstance(item, dict) and item.get("name", item.get("model")) == model), None)
            if loaded is None:
                return _result(
                    ProviderReadinessStatus.NOT_LOADED, version=version, model=model,
                    action="Start a run to load the local model, or issue a warm-up decision.",
                    fallback_ready=fallback_ready,
                )
            loaded_context = loaded.get("context_length")
            if (not isinstance(loaded_context, int) or isinstance(loaded_context, bool)
                    or loaded_context != settings.SYSTEM_ONE_EXPECTED_CONTEXT_TOKENS):
                return _result(
                    ProviderReadinessStatus.UNSUPPORTED_VERSION, version=version, model=model,
                    loaded_context_tokens=loaded_context if isinstance(loaded_context, int) else None,
                    action="Restart Ollama with OLLAMA_CONTEXT_LENGTH set to the configured context size.",
                    fallback_ready=fallback_ready,
                )
            return _result(
                ProviderReadinessStatus.READY, version=version, model=model,
                loaded_context_tokens=loaded_context,
                action="Local System One is ready for decisions.", fallback_ready=fallback_ready,
            )
    except DecisionError:
        return _result(
            ProviderReadinessStatus.UNSUPPORTED_VERSION, model=model,
            action="Installed Ollama/model/template/context differs from the verified profile.",
            fallback_ready=fallback_ready,
        )
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return _result(
            ProviderReadinessStatus.UNAVAILABLE, model=model,
            action="Start the configured Ollama server and check its local endpoint.",
            fallback_ready=fallback_ready,
        )


def decision_provider_readiness():
    result = probe_system_one()
    result["fallback_ready"] = hosted_jev_ready()
    return result
