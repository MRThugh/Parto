# tests/unit/test_conversation_persistence.py
"""
Pure-Python Unit & Restart-Continuity Tests for Parto's Conversation Persistence:
- Save / Load / Update / List / Delete round-trips via JsonConversationRepository
- Schema migration (v0 -> v2 and v1 -> v2) with auto-upgrade on disk
- Crash resilience: corrupt primary JSON recovering from .bak + interrupted write guard
- Path traversal & invalid session_id confinement rejection
- Secret scrubbing on persisted messages, plans, context snapshots, and forms
- ClarificationForm & pending_clarification free-text recovery across simulated restart
- Thread-safe concurrent saves across worker threads
"""

import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from parto.intent.conversation import ConversationManager
from parto.intent.image_gen import encode_solid_rgba_png
from parto.intent.models import (
    AssistantDomainMode,
    ClarificationForm,
    ConversationSession,
    ExecutionPlan,
    FieldWidgetType,
    FormFieldSpec,
    FormSubmission,
    ImagePreviewArtifact,
    IntentMessage,
    IntentStatus,
    ParameterProvenance,
    PlanStep,
    RecognizedIntent,
)
from parto.intent.persistence import CONVERSATION_SCHEMA_VERSION, JsonConversationRepository
from tests.integration.test_intent_agentic_workflows import _InMemoryDocument


class TestJsonConversationRepository(unittest.TestCase):
    def test_save_load_rename_delete_and_schema_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = JsonConversationRepository(tmp)
            preview_file = os.path.join(tmp, "prev1.png")
            valid_png = encode_solid_rgba_png(1, 1, (10, 20, 30, 255))
            with open(preview_file, "wb") as pfh:
                pfh.write(valid_png)
            sess = ConversationSession(
                session_id="sess_alpha_1",
                title="Sky Edit",
                domain_mode=AssistantDomainMode.EDIT,
                messages=[
                    IntentMessage(role="user", text="add layer Sky"),
                    IntentMessage(role="assistant", text="Added layer Sky.", status=IntentStatus.COMPLETED),
                ],
                active_preview=ImagePreviewArtifact(
                    preview_id="prev1",
                    mode="create",
                    prompt="sunset",
                    style="natural",
                    width=1,
                    height=1,
                    aspect_ratio="1:1",
                    provider_id="openai_images",
                    model="gpt-image-1",
                    image_bytes=valid_png,
                    temp_path=preview_file,
                ),
            )
            self.assertTrue(repo.save_conversation(sess))

            path = os.path.join(tmp, "sess_alpha_1.json")
            self.assertTrue(os.path.isfile(path))
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            self.assertEqual(raw["schema_version"], CONVERSATION_SCHEMA_VERSION)
            # Raw pixel bytes must NEVER bloat persisted conversation JSON
            self.assertNotIn("image_bytes", raw["active_preview"])

            loaded = repo.load_conversation("sess_alpha_1")
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.title, "Sky Edit")
            self.assertEqual(loaded.domain_mode, AssistantDomainMode.EDIT)
            self.assertEqual(len(loaded.messages), 2)
            self.assertEqual(loaded.active_preview.preview_id, "prev1")
            self.assertEqual(loaded.active_preview.temp_path, preview_file)
            self.assertEqual(loaded.active_preview.image_bytes, valid_png)

            sess.title = "Renamed Sky"
            self.assertTrue(repo.update_conversation(sess))
            items = repo.list_conversations()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["title"], "Renamed Sky")

            self.assertTrue(repo.delete_conversation("sess_alpha_1"))
            self.assertIsNone(repo.load_conversation("sess_alpha_1"))
            self.assertEqual(repo.list_conversations(), [])

    def test_schema_migration_v0_and_v1_to_v2(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = JsonConversationRepository(tmp)

            # v0 legacy format: plain message dicts with `content` field, no schema_version
            v0_path = os.path.join(tmp, "legacy_v0.json")
            with open(v0_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "id": "legacy_v0",
                        "messages": [
                            {"role": "user", "content": "flip horizontal"},
                            {"role": "assistant", "content": "Done"},
                        ],
                    },
                    fh,
                )

            loaded_v0 = repo.load_conversation("legacy_v0")
            self.assertIsNotNone(loaded_v0)
            self.assertEqual(len(loaded_v0.messages), 2)
            self.assertEqual(loaded_v0.messages[0].text, "flip horizontal")
            with open(v0_path, "r", encoding="utf-8") as fh:
                upgraded_v0 = json.load(fh)
            self.assertEqual(upgraded_v0["schema_version"], CONVERSATION_SCHEMA_VERSION)

            # v1 format without pending_clarification key in context_state
            v1_path = os.path.join(tmp, "legacy_v1.json")
            with open(v1_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "schema_version": 1,
                        "session_id": "legacy_v1",
                        "title": "V1 Chat",
                        "messages": [{"role": "user", "text": "blur"}],
                        "context_state": {"last_prompt": "mountains"},
                    },
                    fh,
                )

            loaded_v1 = repo.load_conversation("legacy_v1")
            self.assertIsNotNone(loaded_v1)
            self.assertEqual(loaded_v1.context_state["last_prompt"], "mountains")
            self.assertIn("pending_clarification", loaded_v1.context_state)

    def test_crash_resilience_backup_recovery_and_interrupted_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = JsonConversationRepository(tmp)
            sess_v1 = ConversationSession(
                session_id="crash_test",
                title="Initial Good State",
                messages=[IntentMessage(role="user", text="hello")],
            )
            self.assertTrue(repo.save_conversation(sess_v1))

            # Second save creates .bak from v1 before updating primary
            sess_v2 = ConversationSession(
                session_id="crash_test",
                title="Second Good State",
                messages=[
                    IntentMessage(role="user", text="hello"),
                    IntentMessage(role="user", text="resize 500x500"),
                ],
            )
            self.assertTrue(repo.save_conversation(sess_v2))

            primary_path = os.path.join(tmp, "crash_test.json")
            bak_path = f"{primary_path}.bak"
            self.assertTrue(os.path.isfile(bak_path))

            # Simulate interrupted atomic replace leaving primary intact
            sess_v3 = ConversationSession(session_id="crash_test", title="Must Not Overwrite")
            with patch("parto.intent.persistence.os.replace", side_effect=OSError("disk full")):
                self.assertFalse(repo.save_conversation(sess_v3))
            loaded_after_abort = repo.load_conversation("crash_test")
            self.assertIsNotNone(loaded_after_abort)
            self.assertEqual(loaded_after_abort.title, "Second Good State")

            # Simulate primary corruption -> recovers automatically from .bak (holding Second Good State backed up before aborted v3 save)
            with open(primary_path, "w", encoding="utf-8") as fh:
                fh.write("{corrupted truncated json")
            recovered = repo.load_conversation("crash_test")
            self.assertIsNotNone(recovered)
            self.assertEqual(recovered.title, "Second Good State")

    def test_path_traversal_and_secret_scrubbing(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = JsonConversationRepository(tmp)
            self.assertIsNone(repo.load_conversation("../etc/passwd"))
            self.assertFalse(repo.delete_conversation("../../outside"))
            bad_sess = ConversationSession(session_id="../escape", title="Evil")
            self.assertFalse(repo.save_conversation(bad_sess))

            secret_openai = "sk-live-secret-abcdef1234567890"
            secret_google = "AIzaSySecretToken1234567890abcd"
            sess = ConversationSession(
                session_id="clean_secrets",
                title="Secret Check",
                messages=[
                    IntentMessage(role="user", text=f"use key {secret_openai} and {secret_google}"),
                ],
                pending_plan=ExecutionPlan(
                    steps=[
                        PlanStep(
                            step_id="s1",
                            capability_id="cap.layer.rename",
                            params={"new_name": "Safe", "api_key": secret_openai},
                        )
                    ]
                ),
            )
            self.assertTrue(repo.save_conversation(sess))
            with open(os.path.join(tmp, "clean_secrets.json"), "r", encoding="utf-8") as fh:
                raw_text = fh.read()
            self.assertNotIn(secret_openai, raw_text)
            self.assertNotIn(secret_google, raw_text)

    def test_concurrent_thread_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = JsonConversationRepository(tmp)
            errors = []

            def _worker(tid: int) -> None:
                try:
                    for step in range(10):
                        sess = ConversationSession(
                            session_id=f"thread_{tid}",
                            title=f"Worker {tid} Step {step}",
                            messages=[IntentMessage(role="user", text=f"msg {step}")],
                        )
                        if not repo.save_conversation(sess):
                            errors.append(f"save failed {tid}:{step}")
                        loaded = repo.load_conversation(f"thread_{tid}")
                        if loaded is None:
                            errors.append(f"load failed {tid}:{step}")
                except Exception as exc:
                    errors.append(str(exc))

            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()

            self.assertEqual(errors, [])
            self.assertEqual(len(repo.list_conversations()), 6)


class TestConversationManagerPersistenceContinuity(unittest.TestCase):
    def test_restart_restores_sessions_clarification_form_and_free_text_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = _InMemoryDocument()
            doc.new_document(200, 100)

            repo1 = JsonConversationRepository(tmp)
            cm1 = ConversationManager(repository=repo1, auto_load=True)
            s1_id = cm1.active_session.session_id

            # Session 1: trigger UniversalClarificationEngine form (missing height)
            r_form = cm1.process_message("resize width to 640", doc)
            self.assertEqual(r_form.status, IntentStatus.NEEDS_CLARIFICATION)
            self.assertIsNotNone(r_form.clarification_form)
            form_id = r_form.clarification_form.form_id
            cap_id = r_form.clarification_form.capability_id

            # Session 2: trigger free-text pending_clarification ("opacity" missing value)
            s2 = cm1.create_session("Opacity Work")
            self.assertTrue(cm1.rename_session(s2.session_id, "Opacity Renamed"))
            r_pend = cm1.process_message("opacity", doc)
            self.assertEqual(r_pend.status, IntentStatus.NEEDS_CLARIFICATION)
            self.assertIsNotNone(cm1.context_manager.pending_clarification)

            # Simulate full app restart with brand-new ConversationManager & repository
            repo2 = JsonConversationRepository(tmp)
            cm2 = ConversationManager(repository=repo2, auto_load=True)
            sessions = {s.session_id: s for s in cm2.list_sessions()}
            self.assertEqual(len(sessions), 2)
            self.assertEqual(sessions[s2.session_id].title, "Opacity Renamed")

            # Active session on reload is most recently updated (s2), completes via free-text reply!
            self.assertEqual(cm2.active_session.session_id, s2.session_id)
            done_free = cm2.process_message("45%", doc)
            self.assertEqual(done_free.status, IntentStatus.COMPLETED)
            self.assertAlmostEqual(doc.active_layer.opacity, 0.45, places=2)

            # Switch back to Session 1 and submit restored ClarificationForm
            self.assertTrue(cm2.switch_session(s1_id))
            self.assertIsNotNone(cm2.active_form)
            self.assertEqual(cm2.active_form.form_id, form_id)
            done_form = cm2.submit_clarification_form(
                FormSubmission(form_id=form_id, capability_id=cap_id, values={"height": 360}),
                doc,
            )
            self.assertEqual(done_form.status, IntentStatus.COMPLETED)
            self.assertEqual((doc.width, doc.height), (640, 360))

            # Verify deletion persists and prevents deleting final remaining session
            self.assertTrue(cm2.delete_session(s2.session_id))
            self.assertFalse(cm2.delete_session(s1_id))
            cm3 = ConversationManager(repository=JsonConversationRepository(tmp), auto_load=True)
            self.assertEqual(len(cm3.list_sessions()), 1)
            self.assertEqual(cm3.active_session.session_id, s1_id)


if __name__ == "__main__":
    unittest.main()
