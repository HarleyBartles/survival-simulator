"""Fail-closed context admission for the measured local d1:3b System One pair."""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from world.decision import DecisionError
from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE


PINNED_MODEL = SYSTEM_ONE_VERIFIED_PROFILE.model
PINNED_MODEL_DIGEST = SYSTEM_ONE_VERIFIED_PROFILE.model_digest
PINNED_SERVER_VERSION = SYSTEM_ONE_VERIFIED_PROFILE.server_version
PINNED_TEMPLATE_SHA256 = SYSTEM_ONE_VERIFIED_PROFILE.template_sha256
PINNED_TOKENIZER_SHA256 = SYSTEM_ONE_VERIFIED_PROFILE.tokenizer_sha256
PINNED_TOKENIZER_REVISION = SYSTEM_ONE_VERIFIED_PROFILE.tokenizer_revision
VERIFIED_CONTEXT_TOKENS = SYSTEM_ONE_VERIFIED_PROFILE.context_tokens
OUTPUT_RESERVE_TOKENS = SYSTEM_ONE_VERIFIED_PROFILE.output_reserve_tokens


def tokenizer_path():
    configured = os.environ.get("SYSTEM_ONE_TOKENIZER_PATH")
    if configured:
        return Path(configured)
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return local_app_data / "survival-simulator" / "systemone" / "d1-tokenizer.json"


@lru_cache(maxsize=4)
def _load_tokenizer(path_text, file_size, modified_ns, expected_sha256):
    path = Path(path_text)
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise DecisionError("local_context_unverified", "Pinned System One tokenizer is unavailable") from error
    if digest != expected_sha256:
        raise DecisionError("local_context_unverified", "Pinned System One tokenizer checksum does not match")
    try:
        from tokenizers import Tokenizer
        return Tokenizer.from_file(str(path))
    except (ImportError, OSError, ValueError) as error:
        raise DecisionError("local_context_unverified", "Pinned System One tokenizer could not be loaded") from error


def load_tokenizer(path=None):
    path = Path(path or tokenizer_path())
    try:
        stat = path.stat()
    except OSError as error:
        raise DecisionError("local_context_unverified", "Pinned System One tokenizer is unavailable") from error
    return _load_tokenizer(str(path.resolve()), stat.st_size, stat.st_mtime_ns, PINNED_TOKENIZER_SHA256)


def systemone_prompt(body):
    """Render the exact single text choice shape calibrated against Ollama 0.40.21."""
    if set(body) != {"model", "state", "questions"} or len(body["questions"]) != 1:
        raise DecisionError("local_context_unverified", "System One request shape is outside the verified profile")
    state = json.dumps(body["state"], ensure_ascii=False, indent=2)
    request_id, question = next(iter(body["questions"].items()))
    criteria = question.get("criteria")
    if question.get("type") != "choice" or not isinstance(criteria, dict) or not 2 <= len(criteria) <= 26:
        raise DecisionError("local_choice_limit", "System One supports 2 to 26 text choice options")
    rendered = "<|startoftext|><|im_start|>user\n" + state + "\n\n\nQUESTION:\n"
    rendered += question["instructions"] + "\n\nOptions:\n"
    for index, (key, description) in enumerate(criteria.items()):
        rendered += chr(ord("A") + index) + " " + (description if description else key.replace("_", " "))
        if index < len(criteria) - 1:
            rendered += "\n"
    rendered += "\n\nReply with the option code only.<|im_end|>\n<|im_start|>assistant\n"
    return rendered


def count_prompt_tokens(body, *, path=None):
    prompt = systemone_prompt(body)
    tokenizer = load_tokenizer(path)
    try:
        return len(tokenizer.encode(prompt, add_special_tokens=False).ids)
    except (TypeError, ValueError) as error:
        raise DecisionError("local_context_unverified", "System One prompt could not be tokenized safely") from error


def verify_context_profile(*, model, model_digest, template, context_tokens, version):
    if model != PINNED_MODEL or model_digest != PINNED_MODEL_DIGEST:
        raise DecisionError("local_model_unsupported", "Loaded System One model is outside the verified profile")
    if version != PINNED_SERVER_VERSION:
        raise DecisionError("local_version_unsupported", "Ollama version is outside the verified System One profile")
    if not isinstance(template, str) or hashlib.sha256(template.encode("utf-8")).hexdigest() != PINNED_TEMPLATE_SHA256:
        raise DecisionError("local_template_unsupported", "Ollama System One template differs from the verified profile")
    if context_tokens != VERIFIED_CONTEXT_TOKENS:
        raise DecisionError("local_context_unverified",
                             f"Ollama serving context differs from the verified {VERIFIED_CONTEXT_TOKENS}-token profile")
