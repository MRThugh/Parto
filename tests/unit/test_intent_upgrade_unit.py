# tests/unit/test_intent_upgrade_unit.py
"""
Pure-Python Unit Tests for the Upgraded Parto Agentic Intent System:
- KnowledgeBase extensibility, EN/FA/Mixed synonyms, controlled typo normalization
- Smart clause splitting & generative prompt preservation (ZWNJ, punctuation, "and"/"و")
- CapabilityRegistry dynamic register/unregister, handler binding, search, 28 capabilities
- UniversalClarificationEngine single-form creation, provenance, no-reask, validation
- ContextManager session snapshots, selection tracking, plural anaphora expansion
- IntentRecognizer domain routing, controlled fuzzy matching, ambiguity detection
- ActionPlanner MAX_PLAN_STEPS & DAG cycle detection
- ImageGenerationProvider adapters (Null/OpenAI/Gemini/A1111) & WorkflowCoordinator
"""

import base64
import io
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from parto.intent.clarification import UniversalClarificationEngine
from parto.intent.context import ContextManager
from parto.intent.executor import ExecutionAdapter
from parto.intent.image_gen import (
    Automatic1111LocalProvider,
    GeminiImagenProvider,
    ImageGenRequest,
    ImageInpaintRequest,
    ImageWorkflowCoordinator,
    NullImageProvider,
    OpenAIImagesProvider,
    create_image_provider_from_preferences,
    encode_solid_rgba_png,
    inspect_image_header,
    validate_image_bytes,
)
from parto.intent.knowledge_base import IntentRule, get_knowledge_base
from parto.intent.models import (
    AssistantDomainMode,
    CapabilityDefinition,
    CapabilityParameter,
    ExecutionPlan,
    FieldWidgetType,
    FormSubmission,
    LanguageCode,
    ParameterProvenance,
    PlanExecutionStatus,
    PlanStep,
    RecognizedIntent,
    StepExecutionResult,
)
from parto.intent.normalization import InputNormalizer
from parto.intent.planner import ActionPlanner, MAX_PLAN_STEPS
from parto.intent.recognizer import IntentRecognizer
from parto.intent.registry import CapabilityRegistry
from parto.intent.security import CredentialStore, ImageGenPreferences


_VALID_1X1_PNG = encode_solid_rgba_png(1, 1, (10, 20, 30, 255))


def _mock_http_response(raw_bytes: bytes):
    class _Resp:
        def __init__(self, b: bytes):
            self._buf = io.BytesIO(b)

        def read(self, n: int = -1):
            return self._buf.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return _Resp(raw_bytes)


class TestNormalizationAndKnowledgeBase(unittest.TestCase):
    def test_typo_normalization_and_zwnj_creative_prompt_preservation(self):
        norm_typo = InputNormalizer.normalize("reszie canvas to 800x600 and add lyer")
        self.assertEqual(norm_typo.dimensions, (800, 600))
        self.assertEqual(len(norm_typo.clauses), 2)

        raw_prompt = "یه تصویر تولید کن از یک شهر آینده‌نگر و آسمان شب با سبک watercolor 16:9"
        norm_create = InputNormalizer.normalize(raw_prompt)
        self.assertEqual(norm_create.aspect_ratio, "16:9")
        self.assertEqual(norm_create.detected_domain, AssistantDomainMode.CREATE)
        self.assertEqual(len(norm_create.clauses), 1)
        self.assertIn("آینده\u200cنگر", norm_create.preserved_prompt)

    def test_protected_compounds_and_bilingual_digits(self):
        norm = InputNormalizer.normalize("فیلتر سیاه و سفید بذار و شفافیت رو ۵۰٪ کن")
        self.assertEqual(norm.language, LanguageCode.FA)
        self.assertEqual(norm.percentages, [50.0])
        self.assertEqual(len(norm.clauses), 2)
        self.assertIn("سیاه و سفید", norm.clauses[0])

    def test_knowledge_base_dynamic_extension(self):
        kb = get_knowledge_base()
        custom = IntentRule(
            capability_id="cap.custom.test_ext",
            domain_mode="edit",
            phrases_en=("holo_glow",),
            phrases_fa=("درخشش هولوگرافیک",),
            base_score=0.88,
        )
        kb.add_rule(custom)
        try:
            rec = IntentRecognizer()
            r = rec.recognize(InputNormalizer.normalize("apply holo_glow"))
            self.assertTrue(any(i.capability_id == "cap.custom.test_ext" for i in r))
        finally:
            kb.custom_rules = [rule for rule in kb.custom_rules if rule.capability_id != "cap.custom.test_ext"]


class TestRegistryAndDynamicCapabilities(unittest.TestCase):
    def test_registry_has_28_capabilities_and_supports_dynamic_registration(self):
        reg = CapabilityRegistry()
        self.assertGreaterEqual(len(reg.list_all()), 28)
        for cid in (
            "cap.image.generate",
            "cap.image.edit",
            "cap.image.inpaint",
            "cap.image.import_generated",
        ):
            self.assertTrue(reg.has(cid), f"Missing capability {cid}")

        cap = CapabilityDefinition(
            capability_id="cap.plugin.vignette",
            category="filter",
            title_en="Apply Vignette",
            title_fa="اعمال وینیت",
            description="Apply subtle radial vignette.",
            aliases_en=("vignette",),
            parameters=(
                CapabilityParameter(
                    name="strength",
                    param_type="float",
                    required=False,
                    default=0.5,
                    min_value=0.0,
                    max_value=1.0,
                    title_en="Strength",
                    title_fa="شدت",
                ),
            ),
        )
        called = []
        reg.register(
            cap,
            handler=lambda step, doc, c, b: called.append(step.params)
            or StepExecutionResult(step.step_id, step.capability_id, True, "ok", "خوب"),
        )
        resolved = reg.resolve_alias("vignette")
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.capability_id, "cap.plugin.vignette")
        self.assertIsNotNone(reg.get_handler("cap.plugin.vignette"))
        self.assertTrue(any(c.capability_id == "cap.plugin.vignette" for c in reg.search("vignette")))
        self.assertIn("cap.plugin.vignette", reg.describe_capabilities_text("en"))
        self.assertTrue(reg.unregister("cap.plugin.vignette"))
        self.assertFalse(reg.has("cap.plugin.vignette"))


class TestUniversalClarificationEngine(unittest.TestCase):
    def test_single_form_collects_missing_and_skips_already_provided(self):
        engine = UniversalClarificationEngine()
        ctx = ContextManager().build_context(None)
        intent = RecognizedIntent(
            capability_id="cap.transform.resize",
            params={"width": 1280},
            param_provenance={"width": ParameterProvenance.USER.value},
            needs_clarification=True,
        )
        form = engine.build_form_for_intents([intent], ctx=ctx, document=None)
        self.assertIsNotNone(form)
        field_names = [f.name for f in form.fields]
        # width was already provided by user -> must NOT be re-asked!
        self.assertNotIn("width", field_names)
        self.assertIn("height", field_names)

        # Invalid height (<= 0) triggers field error
        ok_bad, err_en, _, _, _ = engine.validate_submission(
            form, FormSubmission(form_id=form.form_id, capability_id=form.capability_id, values={"height": 0})
        )
        self.assertFalse(ok_bad)
        self.assertTrue(len(err_en) > 0)

        # Valid submission fills missing param with FORM provenance
        ok_good, err_en2, _, updated = engine.apply_submission_to_intents(
            form, FormSubmission(form_id=form.form_id, capability_id=form.capability_id, values={"height": 720})
        )
        self.assertTrue(ok_good, f"Unexpected errors: {err_en2}")
        self.assertEqual(updated[0].params["width"], 1280)
        self.assertEqual(updated[0].params["height"], 720)
        self.assertEqual(updated[0].param_provenance["height"], ParameterProvenance.FORM.value)
        self.assertFalse(updated[0].needs_clarification)

    def test_ambiguous_interpretation_offers_radio_choice(self):
        engine = UniversalClarificationEngine()
        ctx = ContextManager().build_context(None)
        intent = RecognizedIntent(
            capability_id="cap.filter.apply",
            params={},
            confidence=0.62,
            needs_clarification=True,
            alternatives=[("cap.adjust.color", 0.58)],
        )
        form = engine.build_form_for_intents([intent], ctx=ctx)
        self.assertIsNotNone(form)
        self.assertTrue(form.is_ambiguity_choice)
        self.assertEqual(form.fields[0].name, "_capability_choice")
        self.assertEqual(form.fields[0].widget_type, FieldWidgetType.RADIO)

    def test_create_image_form_uses_text_prompt_and_skips_provided_aspect(self):
        engine = UniversalClarificationEngine()
        ctx = ContextManager().build_context(None)
        intent = RecognizedIntent(
            capability_id="cap.image.generate",
            params={"aspect_ratio": "16:9"},
            param_provenance={"aspect_ratio": ParameterProvenance.USER.value},
            needs_clarification=True,
        )
        form = engine.build_form_for_intents([intent], ctx=ctx)
        self.assertIsNotNone(form)
        names = {f.name: f for f in form.fields}
        self.assertIn("prompt", names)
        self.assertEqual(names["prompt"].widget_type, FieldWidgetType.TEXT)
        self.assertNotIn("aspect_ratio", names)


class TestContextRecognizerAndPlanner(unittest.TestCase):
    def test_fuzzy_matching_domain_routing_and_help(self):
        rec = IntentRecognizer()
        self.assertTrue(rec.is_help_request(InputNormalizer.normalize("What can you do?")))
        self.assertTrue(rec.is_help_request(InputNormalizer.normalize("چه کارهایی بلدی؟")))

        # Controlled fuzzy match on misspelled filter keyword ("gausian")
        r_fuzzy = rec.recognize(InputNormalizer.normalize("apply gausian filter"))
        self.assertTrue(
            any(i.capability_id == "cap.filter.apply" and i.params.get("filter_name") == "blur" for i in r_fuzzy)
        )

        # Domain routing
        r_create = rec.recognize(
            InputNormalizer.normalize("a futuristic library in Tehran 16:9"),
            domain_mode=AssistantDomainMode.CREATE,
        )
        self.assertEqual(r_create[0].capability_id, "cap.image.generate")
        self.assertEqual(r_create[0].params.get("aspect_ratio"), "16:9")

    def test_context_snapshot_session_state_and_plural_anaphora(self):
        class _Layer:
            def __init__(self, lid, name):
                self.id = lid
                self.name = name
                self.visible = True
                self.opacity = 1.0

        class _Doc:
            has_image = True
            width = 400
            height = 300
            active_layer_index = 0
            filepath = "/tmp/secret_path.png"

            def __init__(self):
                self.layers = [_Layer("1", "BG"), _Layer("2", "FG")]
                self.active_layer = self.layers[0]

        doc = _Doc()
        cm = ContextManager()
        ctx = cm.build_context(doc)
        restricted = cm.export_restricted_snapshot(ctx)
        self.assertNotIn("filepath", restricted)
        self.assertEqual(restricted["layer_count"], 2)

        plural_intent = RecognizedIntent(
            "cap.layer.set_visibility",
            {"visible": False, "target_scope": "all"},
            anaphora_target=True,
            anaphora_kind="all",
        )
        expanded = cm.resolve_intents([plural_intent], ctx, document=doc)
        self.assertEqual(len(expanded), 2)
        self.assertEqual([i.params["layer_index"] for i in expanded], [0, 1])

        cm.last_prompt = "cyberpunk neon city"
        saved = cm.export_state()
        cm2 = ContextManager()
        cm2.restore_state(saved)
        self.assertEqual(cm2.last_prompt, "cyberpunk neon city")

    def test_planner_cycle_detection_and_step_limit(self):
        planner = ActionPlanner()
        cycle_steps = [
            PlanStep("s1", "cap.layer.create", {}, depends_on=["s2"]),
            PlanStep("s2", "cap.filter.apply", {}, depends_on=["s1"]),
        ]
        self.assertTrue(planner.has_cycle(cycle_steps))
        with self.assertRaises(ValueError):
            planner.topological_sort(cycle_steps)

        too_many = [RecognizedIntent("cap.layer.create", {"name": f"L{i}"}) for i in range(MAX_PLAN_STEPS + 5)]
        bounded = planner.build_plan(too_many, ContextManager().build_context(None), LanguageCode.EN)
        self.assertLessEqual(len(bounded.steps), MAX_PLAN_STEPS)

    def test_dag_semantic_dependencies_partial_failure_and_idempotency(self):
        planner = ActionPlanner()
        intents = [
            RecognizedIntent("cap.layer.create", {"name": "FG"}),
            RecognizedIntent("cap.layer.rename", {"new_name": "Hero"}),
            RecognizedIntent("cap.layer.set_opacity", {"opacity": 0.5}),
        ]
        plan = planner.build_plan(intents, ContextManager().build_context(None), LanguageCode.EN)
        # Rename and Set Opacity both depend on Create (step 0), NOT linearly chained s3 -> s2
        self.assertEqual(plan.steps[0].depends_on, [])
        self.assertEqual(plan.steps[1].depends_on, [plan.steps[0].step_id])
        self.assertEqual(plan.steps[2].depends_on, [plan.steps[0].step_id])

        # Non-transactional partial failure: if s2 fails, dependent s3 is SKIPPED, independent s4 executes!
        reg = CapabilityRegistry()
        executed = []
        reg.register(
            CapabilityDefinition("cap.test.ok1", "layer", "OK1", "خوب۱", "ok1"),
            handler=lambda step, d, c, b: executed.append(step.step_id) or StepExecutionResult(step.step_id, step.capability_id, True, "ok", "خوب"),
        )
        reg.register(
            CapabilityDefinition("cap.test.fail", "layer", "Fail", "خطا", "fail"),
            handler=lambda step, d, c, b: StepExecutionResult(step.step_id, step.capability_id, False, "boom", "خطا"),
        )
        reg.register(
            CapabilityDefinition("cap.test.dep", "layer", "Dep", "وابسته", "dep"),
            handler=lambda step, d, c, b: executed.append(step.step_id) or StepExecutionResult(step.step_id, step.capability_id, True, "ok", "خوب"),
        )
        reg.register(
            CapabilityDefinition("cap.test.indep", "layer", "Indep", "مستقل", "indep"),
            handler=lambda step, d, c, b: executed.append(step.step_id) or StepExecutionResult(step.step_id, step.capability_id, True, "ok", "خوب"),
        )
        dag_plan = ExecutionPlan(
            use_transaction=False,
            steps=[
                PlanStep("s1", "cap.test.ok1", {}),
                PlanStep("s2", "cap.test.fail", {}, depends_on=["s1"]),
                PlanStep("s3", "cap.test.dep", {}, depends_on=["s2"]),
                PlanStep("s4", "cap.test.indep", {}, depends_on=["s1"]),
            ],
        )
        executor = ExecutionAdapter(reg)
        dummy_doc = object()
        results, rolled_back, err_en, err_fa = executor.execute_plan(dag_plan, document=dummy_doc)
        self.assertFalse(rolled_back)
        self.assertEqual(dag_plan.status, PlanExecutionStatus.PARTIAL)
        self.assertIn("s1", executed)
        self.assertIn("s4", executed)
        self.assertNotIn("s3", executed)
        by_id = {r.step_id: r for r in results}
        self.assertTrue(by_id["s3"].data.get("skipped"))

        # Idempotency cache deduplicates ONLY when explicit idempotency_key is provided
        idem_calls = []
        reg.register(
            CapabilityDefinition("cap.test.idem", "layer", "Idem", "تکرارپذیر", "idem"),
            handler=lambda step, d, c, b: idem_calls.append(step.step_id) or StepExecutionResult(step.step_id, step.capability_id, True, "ok", "خوب"),
        )
        p_idem1 = ExecutionPlan(steps=[PlanStep("x1", "cap.test.idem", {}, idempotency_key="unique-op-42")])
        p_idem2 = ExecutionPlan(steps=[PlanStep("x1", "cap.test.idem", {}, idempotency_key="unique-op-42")])
        executor.execute_plan(p_idem1, document=dummy_doc)
        executor.execute_plan(p_idem2, document=dummy_doc)
        self.assertEqual(len(idem_calls), 1)

        # Without idempotency_key, repeating the same capability runs every time
        p_rep1 = ExecutionPlan(steps=[PlanStep("y1", "cap.test.idem", {})])
        p_rep2 = ExecutionPlan(steps=[PlanStep("y1", "cap.test.idem", {})])
        executor.execute_plan(p_rep1, document=dummy_doc)
        executor.execute_plan(p_rep2, document=dummy_doc)
        self.assertEqual(len(idem_calls), 3)


class TestImageGenerationProvidersAndWorkflow(unittest.TestCase):
    def test_inspect_image_header_and_null_provider(self):
        fmt, w, h = inspect_image_header(_VALID_1X1_PNG)
        self.assertEqual((fmt, w, h), ("png", 1, 1))
        with self.assertRaises(ValueError):
            inspect_image_header(b"<html>not an image</html>")

        # Corrupt CRC in PNG must be rejected by structural validator
        corrupt_crc = bytearray(_VALID_1X1_PNG)
        corrupt_crc[29] ^= 0xFF
        with self.assertRaises(ValueError):
            validate_image_bytes(bytes(corrupt_crc))

        # Decompression / dimension bomb rejection
        huge_ihdr = bytearray(_VALID_1X1_PNG)
        huge_ihdr[16:20] = (99999).to_bytes(4, "big")
        with self.assertRaises(ValueError):
            validate_image_bytes(bytes(huge_ihdr))

        # MIME mismatch rejection
        with self.assertRaises(ValueError) as ctx_mime:
            validate_image_bytes(_VALID_1X1_PNG, expected_mime="image/jpeg")
        self.assertIn("mismatch", str(ctx_mime.exception).lower())

        null_p = NullImageProvider()
        res = null_p.generate_image(ImageGenRequest(prompt="test"))
        self.assertFalse(res.success)
        ok, msg_en, _ = null_p.test_connection()
        self.assertFalse(ok)
        self.assertIn("not configured", msg_en.lower())

    def test_openai_gemini_a1111_providers_mocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            creds = CredentialStore(base_dir=tmp, use_keyring=False)
            creds.set_image_api_key("img-secret-openai-9999", "openai_images")
            creds.set_image_api_key("img-secret-gemini-8888", "gemini_imagen")

            b64_png = base64.b64encode(_VALID_1X1_PNG).decode("ascii")

            oa = OpenAIImagesProvider(
                endpoint_url="https://api.openai.com/v1",
                model="gpt-image-1",
                credential_store=creds,
            )
            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response(json.dumps({"data": [{"b64_json": b64_png}]}).encode())):
                res_oa = oa.generate_image(ImageGenRequest(prompt="neon fox"))
            self.assertTrue(res_oa.success)
            self.assertEqual(res_oa.image_bytes, _VALID_1X1_PNG)

            gm = GeminiImagenProvider(
                endpoint_url="https://generativelanguage.googleapis.com/v1beta",
                model="imagen-3.0-generate-002",
                credential_store=creds,
                provider_type="gemini_imagen",
            )
            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response(json.dumps({"predictions": [{"bytesBase64Encoded": b64_png}]}).encode())):
                res_gm = gm.generate_image(ImageGenRequest(prompt="persian garden"))
            self.assertTrue(res_gm.success)
            self.assertEqual(res_gm.image_bytes, _VALID_1X1_PNG)

            a1111 = Automatic1111LocalProvider()
            self.assertFalse(a1111.requires_api_key)
            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response(json.dumps({"images": [b64_png]}).encode())):
                res_a = a1111.inpaint(
                    ImageInpaintRequest(prompt="fix sky", source_image_bytes=_VALID_1X1_PNG, mask_image_bytes=_VALID_1X1_PNG)
                )
            self.assertTrue(res_a.success)

            ev = threading.Event()
            ev.set()
            res_cancel = oa.generate_image(ImageGenRequest(prompt="cancel me"), cancel_event=ev)
            self.assertTrue(res_cancel.cancelled)

            prefs = ImageGenPreferences(enabled=True, provider_type="openai_images")
            built = create_image_provider_from_preferences(prefs, creds)
            self.assertIsInstance(built, OpenAIImagesProvider)

    def test_workflow_coordinator_temp_lifecycle_and_reject_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            creds = CredentialStore(base_dir=tmp, use_keyring=False)
            creds.set_image_api_key("img-secret-oa-1234", "openai_images")
            prov = OpenAIImagesProvider(
                endpoint_url="https://api.openai.com/v1",
                model="gpt-image-1",
                credential_store=creds,
            )
            wf = ImageWorkflowCoordinator(provider=prov)
            b64_png = base64.b64encode(_VALID_1X1_PNG).decode("ascii")
            with patch("parto.intent.image_gen.providers.urlopen", return_value=_mock_http_response(json.dumps({"data": [{"b64_json": b64_png}]}).encode())):
                art, err_en, _, cancelled = wf.run_create({"prompt": "mountain dawn"})
            self.assertIsNotNone(art)
            self.assertIsNone(err_en)
            self.assertFalse(cancelled)
            self.assertIsNotNone(art.temp_path)
            self.assertTrue(os.path.isfile(art.temp_path))

            saved_path = art.temp_path
            self.assertTrue(wf.reject_preview(art.preview_id))
            self.assertFalse(os.path.exists(saved_path))
            wf.cleanup_temp_files()

            # GeminiImagenProvider does not support inpainting -> workflow must reject cleanly
            class _OpenDoc:
                has_image = True
                width = 1
                height = 1
                active_layer = None
                png_bytes = _VALID_1X1_PNG

            gm_only = GeminiImagenProvider(
                endpoint_url="https://generativelanguage.googleapis.com/v1beta",
                model="imagen-3.0-generate-002",
                credential_store=creds,
            )
            wf_gm = ImageWorkflowCoordinator(provider=gm_only)
            art_inpaint, err_inpaint, _, _ = wf_gm.run_inpaint({"prompt": "fix"}, document=_OpenDoc())
            self.assertIsNone(art_inpaint)
            self.assertIn("does not support", (err_inpaint or "").lower())


if __name__ == "__main__":
    unittest.main()
