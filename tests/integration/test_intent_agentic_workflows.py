# tests/integration/test_intent_agentic_workflows.py
"""
Pure-Python End-to-End Integration Tests for Parto's Upgraded Agentic Creative Assistant.
Uses a faithful in-memory Architecture 2.0 Document + HistoryManager + Canvas + BrushTool
double (zero Qt/Pillow runtime dependency) so full multi-turn workflows run under `python3 -m unittest`.

Covers:
1. Backward-compatible EN / FA / Mixed NLU execution & Architecture 2.0 Undo/Redo parity
2. Generative Create Workflow -> Preview -> Import as Layer / New Document / Regenerate / Reject
3. Generative Edit & Inpaint Workflow -> Privacy Upload Consent -> Mask Extraction -> Non-destructive Preview Import
4. Universal Clarification Engine -> Single ClarificationForm submission + Free-text follow-up
5. Multi-Session management, Edit & Rerun, Capabilities Help, Plural Anaphora, Medium-confidence Gate
6. Zero-network offline guarantee when External AI is disabled
"""

import base64
import copy
import io
import json
import os
import tempfile
import unittest
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, List, Optional
from unittest.mock import patch

from parto.intent import (
    AgentPermissions,
    AssistantDomainMode,
    ConversationManager,
    FormSubmission,
    IntentStatus,
    RecognizedIntent,
    VerificationStatus,
)
from parto.intent.image_gen import ImageWorkflowCoordinator, OpenAIImagesProvider, encode_solid_rgba_png
from parto.intent.persistence import JsonConversationRepository
from parto.intent.providers import create_provider_from_preferences
from parto.intent.security import AIPreferences, CredentialStore


_VALID_1X1_PNG = encode_solid_rgba_png(1, 1, (10, 20, 30, 255))


def _mock_http_response(payload_dict):
    raw = json.dumps(payload_dict).encode("utf-8")

    class _FakeResp:
        def __init__(self, b):
            self._buf = io.BytesIO(b)

        def read(self, n: int = -1):
            return self._buf.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return _FakeResp(raw)


@dataclass
class _MemLayer:
    name: str
    opacity: float = 1.0
    visible: bool = True
    filters: List[str] = field(default_factory=list)
    adjustments: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    image: Any = None


class _MemCommand:
    def __init__(self, desc: str, do_fn, undo_fn):
        self._desc = desc
        self._do = do_fn
        self._undo = undo_fn

    def execute(self):
        self._do()

    def undo(self):
        self._undo()

    def description(self) -> str:
        return self._desc


class _MemHistoryManager:
    def __init__(self):
        self._undo_stack: List[Any] = []
        self._redo_stack: List[Any] = []
        self._tx_cmds: Optional[List[_MemCommand]] = None

    @property
    def undo_count(self) -> int:
        return len(self._undo_stack)

    @property
    def redo_count(self) -> int:
        return len(self._redo_stack)

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    @property
    def is_clean(self) -> bool:
        return len(self._undo_stack) == 0

    @property
    def is_in_transaction(self) -> bool:
        return self._tx_cmds is not None

    def clear(self):
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._tx_cmds = None

    def push(self, cmd: _MemCommand):
        cmd.execute()
        if self._tx_cmds is not None:
            self._tx_cmds.append(cmd)
        else:
            self._undo_stack.append(cmd)
            self._redo_stack.clear()

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        cmd = self._undo_stack.pop()
        cmd.undo()
        self._redo_stack.append(cmd)
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        cmd = self._redo_stack.pop()
        cmd.execute()
        self._undo_stack.append(cmd)
        return True

    @contextmanager
    def transaction(self, description: str = "Transaction"):
        self._tx_cmds = []
        try:
            yield
        except Exception:
            for c in reversed(self._tx_cmds):
                c.undo()
            self._tx_cmds = None
            raise
        else:
            batch = list(self._tx_cmds)
            self._tx_cmds = None
            if batch:
                compound = _MemCommand(
                    description,
                    lambda: [c.execute() for c in batch],
                    lambda: [c.undo() for c in reversed(batch)],
                )
                self._undo_stack.append(compound)
                self._redo_stack.clear()


class _MemController:
    def __init__(self, doc: "_InMemoryDocument"):
        self._doc = doc

    def rename_layer(self, index: int, new_name: str, **_kwargs) -> bool:
        if not (0 <= index < len(self._doc.layers)) or not new_name:
            return False

        def _m():
            self._doc.layers[index].name = new_name

        self._doc._run_snapshot_cmd("Rename Layer", _m)
        return True


class _InMemoryDocument:
    """Headless Architecture 2.0 Document double implementing all ExecutionAdapter methods."""

    def __init__(self):
        self.history = _MemHistoryManager()
        self.controller = _MemController(self)
        self.layers: List[_MemLayer] = []
        self.active_layer_index: int = -1
        self.width: int = 0
        self.height: int = 0
        self.has_image: bool = False
        self.filepath: Optional[str] = None
        self.png_bytes: bytes = _VALID_1X1_PNG
        self.invalidated_count: int = 0

    @property
    def active_layer(self) -> Optional[_MemLayer]:
        if 0 <= self.active_layer_index < len(self.layers):
            return self.layers[self.active_layer_index]
        return None

    def _restore_snapshot(self, *_args, **_kwargs):
        pass

    def invalidate_composite(self):
        self.invalidated_count += 1

    def new_document(self, width: int = 800, height: int = 600, initial_image: Any = None):
        self.history.clear()
        self.width = width
        self.height = height
        self.layers = [_MemLayer(name="Background", image=initial_image)]
        self.active_layer_index = 0
        self.has_image = True

    def undo(self) -> bool:
        return self.history.undo()

    def redo(self) -> bool:
        return self.history.redo()

    def _run_snapshot_cmd(self, desc: str, mutator):
        snap_layers = copy.deepcopy(self.layers)
        snap_idx = self.active_layer_index
        snap_w, snap_h = self.width, self.height
        after = {}

        def _do():
            if "layers" in after:
                self.layers = copy.deepcopy(after["layers"])
                self.active_layer_index = after["idx"]
                self.width, self.height = after["w"], after["h"]
            else:
                mutator()
                after["layers"] = copy.deepcopy(self.layers)
                after["idx"] = self.active_layer_index
                after["w"] = self.width
                after["h"] = self.height

        def _undo():
            self.layers = copy.deepcopy(snap_layers)
            self.active_layer_index = snap_idx
            self.width, self.height = snap_w, snap_h

        self.history.push(_MemCommand(desc, _do, _undo))

    def add_layer(self, image_or_color: Any = None, name: Optional[str] = None, image: Any = None):
        actual_img = image if image is not None else image_or_color

        def _m():
            lay = _MemLayer(name=name or f"Layer {len(self.layers) + 1}", image=actual_img)
            self.layers.append(lay)
            self.active_layer_index = len(self.layers) - 1

        self._run_snapshot_cmd("Add Layer", _m)
        return self.active_layer

    def remove_layer_by_id(self, layer_id: str, push_history: bool = True) -> bool:
        for i, l in enumerate(self.layers):
            if l.id == layer_id:
                if len(self.layers) <= 1:
                    return False

                def _m():
                    self.layers.pop(i)
                    self.active_layer_index = min(i, len(self.layers) - 1)

                self._run_snapshot_cmd("Delete Layer", _m)
                return True
        return False

    def remove_active_layer(self) -> bool:
        if len(self.layers) <= 1 or self.active_layer_index < 0:
            return False
        idx = self.active_layer_index

        def _m():
            self.layers.pop(idx)
            self.active_layer_index = min(idx, len(self.layers) - 1)

        self._run_snapshot_cmd("Delete Active Layer", _m)
        return True

    def duplicate_active_layer(self):
        if self.active_layer_index < 0:
            return None
        idx = self.active_layer_index

        def _m():
            src = self.layers[idx]
            dup = _MemLayer(name=f"{src.name} Copy", opacity=src.opacity, visible=src.visible, filters=list(src.filters))
            self.layers.insert(idx + 1, dup)
            self.active_layer_index = idx + 1

        self._run_snapshot_cmd("Duplicate Layer", _m)
        return self.active_layer

    def set_layer_opacity(self, index: int, opacity: float, record_history: bool = True) -> bool:
        if not (0 <= index < len(self.layers)):
            return False

        def _m():
            self.layers[index].opacity = max(0.0, min(1.0, float(opacity)))

        if record_history:
            self._run_snapshot_cmd("Set Layer Opacity", _m)
        else:
            _m()
        return True

    def set_layer_visible(self, index: int, visible: bool) -> bool:
        if not (0 <= index < len(self.layers)):
            return False

        def _m():
            self.layers[index].visible = bool(visible)

        self._run_snapshot_cmd("Set Layer Visibility", _m)
        return True

    def set_active_layer_index(self, index: int) -> bool:
        if 0 <= index < len(self.layers):
            self.active_layer_index = index
            return True
        return False

    def move_layer_up(self) -> bool:
        idx = self.active_layer_index
        if not (0 <= idx < len(self.layers) - 1):
            return False

        def _m():
            self.layers[idx], self.layers[idx + 1] = self.layers[idx + 1], self.layers[idx]
            self.active_layer_index = idx + 1

        self._run_snapshot_cmd("Move Layer Up", _m)
        return True

    def move_layer_down(self) -> bool:
        idx = self.active_layer_index
        if not (0 < idx < len(self.layers)):
            return False

        def _m():
            self.layers[idx], self.layers[idx - 1] = self.layers[idx - 1], self.layers[idx]
            self.active_layer_index = idx - 1

        self._run_snapshot_cmd("Move Layer Down", _m)
        return True

    def merge_down(self) -> bool:
        idx = self.active_layer_index
        if not (0 < idx < len(self.layers)):
            return False

        def _m():
            self.layers.pop(idx)
            self.active_layer_index = idx - 1

        self._run_snapshot_cmd("Merge Down", _m)
        return True

    def resize_document(self, width: int, height: int):
        def _m():
            self.width, self.height = int(width), int(height)

        self._run_snapshot_cmd("Resize Document", _m)

    def crop_document(self, rect):
        x1, y1, x2, y2 = rect

        def _m():
            self.width = max(1, x2 - x1)
            self.height = max(1, y2 - y1)

        self._run_snapshot_cmd("Crop Document", _m)

    def rotate_document(self, clockwise: bool = True):
        def _m():
            self.width, self.height = self.height, self.width

        self._run_snapshot_cmd("Rotate 90", _m)

    def rotate_180_document(self):
        self._run_snapshot_cmd("Rotate 180", lambda: None)

    def flip_horizontal_document(self):
        self._run_snapshot_cmd("Flip Horizontal", lambda: None)

    def flip_vertical_document(self):
        self._run_snapshot_cmd("Flip Vertical", lambda: None)

    def apply_filter(self, filter_name: str):
        def _m():
            if self.active_layer:
                self.active_layer.filters.append(filter_name)

        self._run_snapshot_cmd(f"Filter {filter_name}", _m)

    def apply_color_adjustments(self, **kwargs):
        def _m():
            if self.active_layer:
                self.active_layer.adjustments.update(kwargs)

        self._run_snapshot_cmd("Adjustments", _m)

    def remove_background(self, tolerance: int = 28, feather_radius: int = 2):
        self._run_snapshot_cmd("Remove Background", lambda: None)


class _InMemoryCanvas:
    def __init__(self, doc: _InMemoryDocument):
        self.doc = doc
        self.selection_state = "none"
        self.zoom_factor = 1.0

    def select_all(self):
        self.selection_state = "all"
        return True

    def deselect(self):
        self.selection_state = "none"
        return True

    def invert_selection(self):
        self.selection_state = "inverted"
        return True

    def zoom_in(self):
        self.zoom_factor *= 1.25

    def zoom_out(self):
        self.zoom_factor *= 0.8

    def zoom_fit(self):
        self.zoom_factor = 1.0

    def zoom_actual(self):
        self.zoom_factor = 1.0

    def export_selection_mask_png(self) -> bytes:
        return _VALID_1X1_PNG


class TestBackwardCompatibleBilingualExecution(unittest.TestCase):
    def test_persian_english_mixed_nlu_and_atomic_transaction_undo(self):
        doc = _InMemoryDocument()
        doc.new_document(100, 80)
        cm = ConversationManager()

        res = cm.process_message("لایه جدید به نام Sky بساز و فیلتر blur بذار و شفافیتش رو ۵۰٪ کن", doc)
        self.assertEqual(res.status, IntentStatus.COMPLETED, f"Got {res.status}: {res.message_en}")
        self.assertTrue(res.verified)
        self.assertEqual(len(doc.layers), 2)
        self.assertEqual(doc.active_layer.name, "Sky")
        self.assertAlmostEqual(doc.active_layer.opacity, 0.50, places=2)
        self.assertEqual(doc.active_layer.filters, ["blur"])

        # Single atomic Undo reverts all 3 steps!
        self.assertEqual(doc.history.undo_count, 1)
        self.assertTrue(doc.undo())
        self.assertEqual(len(doc.layers), 1)
        self.assertTrue(doc.redo())
        self.assertEqual(len(doc.layers), 2)

    def test_vague_unsupported_and_medium_confidence_handling(self):
        doc = _InMemoryDocument()
        doc.new_document(120, 120)
        cm = ConversationManager()

        self.assertEqual(cm.process_message("درستش کن", doc).status, IntentStatus.NEEDS_CLARIFICATION)

        unsup_fa = cm.process_message("یه متن اضافه کن", doc)
        self.assertEqual(unsup_fa.status, IntentStatus.FAILED)
        self.assertIn("پشتیبانی", unsup_fa.message_fa)

        unsup_en = cm.process_message("Add text with a drop shadow and export as PDF", doc)
        self.assertEqual(unsup_en.status, IntentStatus.FAILED)
        self.assertIn("not currently supported", unsup_en.message_en.lower())

        class _MedProv:
            name = "native"

            def recognize(self, norm, context_snapshot, registry, cancel_event=None):
                from parto.intent.providers.base import ProviderResponse

                return ProviderResponse(
                    provider_name="native",
                    intents=[RecognizedIntent("cap.transform.flip", {"axis": "horizontal"}, confidence=0.68)],
                )

        cm.set_provider(_MedProv())
        med = cm.process_message("flip maybe", doc)
        self.assertEqual(med.status, IntentStatus.AWAITING_CONFIRMATION)
        self.assertIn("68%", med.message_en)
        self.assertEqual(cm.confirm_pending(doc).status, IntentStatus.COMPLETED)

    def test_zero_network_in_offline_mode(self):
        def _forbid(*args, **kwargs):
            raise AssertionError("Offline mode attempted network call!")

        with patch("parto.intent.providers.openai_compatible.urlopen", side_effect=_forbid):
            prefs = AIPreferences(ai_enabled=False, mode="native")
            cm = ConversationManager(provider=create_provider_from_preferences(prefs))
            doc = _InMemoryDocument()
            doc.new_document(100, 100)
            self.assertEqual(cm.process_message("یه لایه جدید بساز", doc).status, IntentStatus.COMPLETED)
            self.assertEqual(cm.process_message("Make it brighter", doc).status, IntentStatus.COMPLETED)


class TestGenerativeCreateAndEditWorkflows(unittest.TestCase):
    def _make_manager(self, tmp_dir: str):
        creds = CredentialStore(base_dir=tmp_dir, use_keyring=False)
        creds.set_image_api_key("img-key-test-1234", "openai_images")
        img_prov = OpenAIImagesProvider(
            endpoint_url="https://api.openai.com/v1",
            model="gpt-image-1",
            credential_store=creds,
        )
        return ConversationManager(image_provider=img_prov)

    def test_create_workflow_preview_accept_new_layer_new_doc_and_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = _InMemoryDocument()
            doc.new_document(512, 512)
            cm = self._make_manager(tmp)
            b64_png = base64.b64encode(_VALID_1X1_PNG).decode("ascii")

            cm.set_domain_mode(AssistantDomainMode.CREATE)
            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response({"data": [{"b64_json": b64_png}]})):
                outcome = cm.process_message(
                    "create a cinematic cyberpunk mountain landscape 16:9",
                    doc,
                )

            # Non-destructive: document must NOT mutate until user approves preview!
            self.assertEqual(outcome.status, IntentStatus.AWAITING_PREVIEW_DECISION)
            self.assertIsNotNone(outcome.preview_artifact)
            self.assertIsNotNone(outcome.report)
            self.assertEqual(outcome.verification_status, VerificationStatus.VERIFIED_SUCCESS)
            self.assertEqual(len(doc.layers), 1)

            pid = outcome.preview_artifact.preview_id
            accepted = cm.accept_image_preview(pid, doc, target_mode="new_layer")
            self.assertEqual(accepted.status, IntentStatus.COMPLETED)
            self.assertEqual(len(doc.layers), 2)
            self.assertTrue(doc.layers[-1].name.startswith("AI:"))
            self.assertTrue(doc.undo())
            self.assertEqual(len(doc.layers), 1)

            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response({"data": [{"b64_json": b64_png}]})):
                regen = cm.regenerate_image_preview(pid, doc)
            self.assertEqual(regen.status, IntentStatus.AWAITING_PREVIEW_DECISION)
            new_pid = regen.preview_artifact.preview_id
            temp_path = regen.preview_artifact.temp_path
            self.assertTrue(os.path.isfile(temp_path))

            rej = cm.reject_image_preview(new_pid)
            self.assertEqual(rej.status, IntentStatus.CANCELLED)
            self.assertFalse(os.path.exists(temp_path))
            self.assertEqual(len(doc.layers), 1)

            # Accept as new document replaces active document cleanly
            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response({"data": [{"b64_json": b64_png}]})):
                outcome2 = cm.process_message("create a misty forest", doc)
            pid2 = outcome2.preview_artifact.preview_id
            accepted_doc = cm.accept_image_preview(pid2, doc, target_mode="new_document")
            self.assertEqual(accepted_doc.status, IntentStatus.COMPLETED)
            self.assertEqual((doc.width, doc.height), (1, 1))
            self.assertEqual(len(doc.layers), 1)
            cm.image_workflow.cleanup_temp_files()

    def test_edit_and_inpaint_privacy_consent_and_preview_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = _InMemoryDocument()
            doc.new_document(256, 256)
            canvas = _InMemoryCanvas(doc)
            canvas.select_all()
            cm = self._make_manager(tmp)
            b64_png = base64.b64encode(_VALID_1X1_PNG).decode("ascii")

            perms = AgentPermissions(allow_external_image_upload=True, require_pixel_upload_confirmation=True)
            cm.set_permissions(perms)
            cm.set_domain_mode(AssistantDomainMode.EDIT)
            pending = cm.process_message(
                "inpaint selected region with watercolor flowers",
                doc,
                canvas=canvas,
            )
            self.assertEqual(pending.status, IntentStatus.AWAITING_CONFIRMATION)
            self.assertIn("external", pending.message_en.lower())

            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response({"data": [{"b64_json": b64_png}]})):
                preview_res = cm.confirm_pending(doc, canvas=canvas)
            self.assertEqual(preview_res.status, IntentStatus.AWAITING_PREVIEW_DECISION)
            self.assertTrue(preview_res.preview_artifact.used_mask)
            self.assertEqual(preview_res.preview_artifact.source_layer_name, "Background")

            done = cm.accept_image_preview(preview_res.preview_artifact.preview_id, doc, target_mode="new_layer")
            self.assertEqual(done.status, IntentStatus.COMPLETED)
            self.assertEqual(len(doc.layers), 2)


class TestClarificationFormsSessionsAndAgenticFeatures(unittest.TestCase):
    def test_single_clarification_form_submission_and_free_text_followup(self):
        doc = _InMemoryDocument()
        doc.new_document(200, 100)
        cm = ConversationManager()

        r_form = cm.process_message("resize width to 640", doc)
        self.assertEqual(r_form.status, IntentStatus.NEEDS_CLARIFICATION)
        self.assertIsNotNone(r_form.clarification_form)
        form = r_form.clarification_form
        field_names = [f.name for f in form.fields]
        self.assertNotIn("width", field_names)
        self.assertIn("height", field_names)

        done = cm.submit_clarification_form(
            FormSubmission(form_id=form.form_id, capability_id=form.capability_id, values={"height": 480}),
            doc,
        )
        self.assertEqual(done.status, IntentStatus.COMPLETED)
        self.assertEqual((doc.width, doc.height), (640, 480))

        r1 = cm.process_message("opacity", doc)
        self.assertEqual(r1.status, IntentStatus.NEEDS_CLARIFICATION)
        r2 = cm.process_message("40%", doc)
        self.assertEqual(r2.status, IntentStatus.COMPLETED)
        self.assertAlmostEqual(doc.active_layer.opacity, 0.40, places=2)

    def test_plural_anaphora_sessions_edit_rerun_and_help(self):
        doc = _InMemoryDocument()
        doc.new_document(100, 100)
        doc.add_layer(name="Layer 2")
        cm = ConversationManager()

        h = cm.process_message("what can you do?", doc)
        self.assertEqual(h.status, IntentStatus.COMPLETED)
        self.assertIn("cap.layer.create", h.message_en)

        res_all = cm.process_message("hide all layers", doc)
        self.assertEqual(res_all.status, IntentStatus.COMPLETED)
        self.assertFalse(doc.layers[0].visible)
        self.assertFalse(doc.layers[1].visible)

        s1_id = cm.active_session.session_id
        s2 = cm.create_session("Creative Session")
        self.assertEqual(cm.active_session.session_id, s2.session_id)
        self.assertEqual(len(cm.messages), 0)
        cm.process_message("add layer named Second", doc)
        self.assertGreaterEqual(len(cm.messages), 2)

        cm.switch_session(s1_id)
        self.assertEqual(cm.active_session.session_id, s1_id)
        self.assertTrue(any("hide all layers" in m.text for m in cm.messages))

        cm.switch_session(s2.session_id)
        user_idx = next(i for i, m in enumerate(cm.messages) if m.role == "user")
        rerun = cm.edit_and_rerun(user_idx, "add layer named EditedLayer", doc)
        self.assertEqual(rerun.status, IntentStatus.COMPLETED)
        self.assertEqual(doc.active_layer.name, "EditedLayer")

        self.assertTrue(cm.delete_session(s2.session_id))
        self.assertEqual(cm.active_session.session_id, s1_id)

    def test_full_restart_persistence_and_real_document_add_layer_signature(self):
        import ast

        # Static AST verification that Document.add_layer pops image_or_color from kwargs safely
        with open("parto/document/document.py", "r", encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        add_layer_fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "add_layer"
        )
        arg_names = [a.arg for a in add_layer_fn.args.args]
        self.assertIn("image", arg_names)
        self.assertIn("image_or_color", src)
        self.assertIn("kwargs.pop", src)

        with tempfile.TemporaryDirectory() as tmp:
            doc = _InMemoryDocument()
            doc.new_document(300, 200)
            cm1 = ConversationManager(repository=JsonConversationRepository(tmp), auto_load=True)
            cm1.process_message("add layer named Sky", doc)
            r_form = cm1.process_message("resize width to 640", doc)
            self.assertEqual(r_form.status, IntentStatus.NEEDS_CLARIFICATION)
            form = r_form.clarification_form

            # Simulate cold restart
            cm2 = ConversationManager(repository=JsonConversationRepository(tmp), auto_load=True)
            self.assertGreaterEqual(len(cm2.messages), 3)
            self.assertIsNotNone(cm2.active_form)
            done = cm2.submit_clarification_form(
                FormSubmission(form_id=form.form_id, capability_id=form.capability_id, values={"height": 480}),
                doc,
            )
            self.assertEqual(done.status, IntentStatus.COMPLETED)
            self.assertEqual((doc.width, doc.height), (640, 480))


if __name__ == "__main__":
    unittest.main()
