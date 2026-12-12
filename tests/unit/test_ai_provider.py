# tests/unit/test_ai_provider.py
"""
Unit tests for Optional External AI Provider, CredentialStore isolation,
AIPreferencesStore persistence, secret masking, tool-call safety, and timeouts.
Author: Ali Kamrani (MRThugh)
"""

import io
import json
import os
import socket
import threading
from unittest.mock import patch
from urllib.error import HTTPError

from parto.editor.document import Document
from parto.intent import ConversationManager, IntentStatus
from parto.intent.normalization import InputNormalizer
from parto.intent.providers import (
    NativeIntentProvider,
    OpenAICompatibleProvider,
    create_provider_from_preferences,
)
from parto.intent.registry import get_capability_registry
from parto.intent.security import (
    AIPreferences,
    AIPreferencesStore,
    CredentialStore,
    IntentAuditLogger,
    mask_secret,
)


def _mock_urlopen_json(payload_dict):
    raw = json.dumps(payload_dict).encode("utf-8")

    class _FakeResp:
        def __init__(self, b):
            self._buf = io.BytesIO(b)

        def read(self):
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return _FakeResp(raw)


def test_credential_store_isolation_and_masking(tmp_path):
    base = str(tmp_path)
    creds = CredentialStore(base_dir=base, use_keyring=False)
    prefs_store = AIPreferencesStore(base_dir=base)

    secret = "sk-test-secret-1234567890abcdef"
    creds.set_api_key(secret)
    assert creds.has_api_key() is True
    assert creds.get_api_key() == secret
    assert creds.get_masked_api_key() == "sk-t...cdef"
    assert secret not in creds.get_masked_api_key()

    prefs = AIPreferences(ai_enabled=True, mode="ai", model="gpt-4o-mini", timeout_seconds=15.0)
    prefs_store.save(prefs)
    with open(prefs_store.settings_path, "r", encoding="utf-8") as fh:
        settings_raw = fh.read()
    assert secret not in settings_raw
    assert "api_key" not in settings_raw

    loaded = prefs_store.load()
    assert loaded.ai_enabled is True
    assert loaded.mode == "ai"
    assert loaded.timeout_seconds == 15.0

    audit = IntentAuditLogger()
    entry = audit.record("ai", "ai", "failed", ["cap.layer.create"], [secret], note=f"err with {secret}")
    assert secret not in entry["note"]
    assert mask_secret(secret) in entry["note"]


def test_native_mode_works_completely_offline_when_ai_disabled():
    prefs = AIPreferences(ai_enabled=False, mode="ai")
    provider = create_provider_from_preferences(prefs)
    assert isinstance(provider, NativeIntentProvider)
    ok, msg_en, _ = provider.test_connection()
    assert ok is True
    assert "offline" in msg_en.lower()


def test_openai_provider_tool_call_execution_and_unregistered_rejection(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    creds.set_api_key("sk-mock-valid-key-9999")

    provider = OpenAICompatibleProvider(
        endpoint_url="https://api.example.com/v1/chat/completions",
        model="gpt-4o-mini",
        credential_store=creds,
        timeout_seconds=10.0,
    )

    doc = Document()
    doc.new_document(100, 100)
    cm = ConversationManager(provider=provider)

    # 1. Valid tool call from AI provider executes cleanly through Architecture 2.0
    valid_api_reply = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": "cap__layer__create",
                                "arguments": json.dumps({"name": "AI Layer"}),
                            }
                        }
                    ]
                }
            }
        ]
    }
    with patch("parto.intent.providers.openai_compatible.urlopen", return_value=_mock_urlopen_json(valid_api_reply)):
        outcome = cm.process_message("please make an AI Layer", doc)
    assert outcome.status == IntentStatus.COMPLETED
    assert len(doc.layers) == 2
    assert doc.active_layer.name == "AI Layer"
    assert doc.undo() is True
    assert len(doc.layers) == 1

    # 2. Unregistered tool call is strictly rejected
    bad_api_reply = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {"function": {"name": "system__execute_shell", "arguments": "{\"cmd\":\"rm -rf\"}"}}
                    ]
                }
            }
        ]
    }
    with patch("parto.intent.providers.openai_compatible.urlopen", return_value=_mock_urlopen_json(bad_api_reply)):
        rejected = cm.process_message("run shell", doc)
    assert rejected.status == IntentStatus.FAILED
    assert "unregistered tool" in rejected.message_en.lower()


def test_openai_provider_timeout_auth_error_and_cancellation(tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    creds.set_api_key("sk-secret-key-abcde1234")
    provider = OpenAICompatibleProvider(
        endpoint_url="https://api.example.com/v1/chat/completions",
        model="gpt-4o-mini",
        credential_store=creds,
        timeout_seconds=5.0,
    )
    norm = InputNormalizer.normalize("blur layer")
    reg = get_capability_registry()

    with patch("parto.intent.providers.openai_compatible.urlopen", side_effect=socket.timeout("timed out")):
        res_timeout = provider.recognize(norm, {}, reg)
    assert res_timeout.error_en is not None
    assert "timed out" in res_timeout.error_en.lower()

    http_401 = HTTPError(provider.endpoint_url, 401, "Unauthorized", {}, None)
    with patch("parto.intent.providers.openai_compatible.urlopen", side_effect=http_401):
        ok, msg_en, _ = provider.test_connection()
    assert ok is False
    assert "401" in msg_en
    assert "sk-secret-key-abcde1234" not in msg_en

    ev = threading.Event()
    ev.set()
    res_cancel = provider.recognize(norm, {}, reg, cancel_event=ev)
    assert res_cancel.cancelled is True
