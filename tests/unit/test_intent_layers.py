# tests/unit/test_intent_layers.py
"""
Unit tests verifying each of the 9 layers of Parto's Multi-Layer Intent System independently.
Author: Ali Kamrani (MRThugh)
"""

import threading
import pytest

from parto.editor.document import Document
from parto.intent import (
    ActionPlanner,
    AgentPermissions,
    CapabilityRegistry,
    ContextManager,
    ConversationManager,
    ExecutionAdapter,
    InputNormalizer,
    IntentRecognizer,
    IntentStatus,
    LanguageCode,
    PermissionValidator,
    PlanStep,
    ExecutionPlan,
    RecognizedIntent,
    ResultVerifier,
)


def test_layer2_normalization_english_persian_and_mixed():
    en = InputNormalizer.normalize("Resize canvas to 1280x720 and add layer")
    assert en.language == LanguageCode.EN
    assert en.dimensions == (1280, 720)
    assert len(en.clauses) == 2

    # Arabic character variants (ي/ك) + Persian numerals (۵۰٪) + ZWNJ
    fa = InputNormalizer.normalize("شفافيتِ\u200c لايه را ۵۰٪ كن")
    assert fa.language == LanguageCode.FA
    assert fa.percentages == [50.0]
    assert "شفافیت" in fa.normalized_text
    assert "لایه" in fa.normalized_text
    assert "کن" in fa.normalized_text

    # Protected Persian compound phrase stays intact during clause split
    compound_fa = InputNormalizer.normalize("فیلتر سیاه و سفید بذار و شفافیت رو ۵۰ درصد کن")
    assert len(compound_fa.clauses) == 2
    assert "سیاه و سفید" in compound_fa.clauses[0]

    mixed = InputNormalizer.normalize("یه لایه جدید بساز and rotate 90 cw")
    assert mixed.language == LanguageCode.MIXED
    assert len(mixed.clauses) == 2


def test_layer3_recognizer_bilingual_coverage():
    rec = IntentRecognizer()

    intents_fa = rec.recognize(InputNormalizer.normalize("لایه جدید به نام آسمان بساز"))
    assert len(intents_fa) == 1
    assert intents_fa[0].capability_id == "cap.layer.create"
    assert intents_fa[0].params.get("name") == "آسمان"

    intents_mixed = rec.recognize(InputNormalizer.normalize("resize 640x480 and فیلتر سیاه و سفید بذار"))
    assert [i.capability_id for i in intents_mixed] == ["cap.transform.resize", "cap.filter.apply"]
    assert intents_mixed[0].params == {"width": 640, "height": 480}
    assert intents_mixed[1].params == {"filter_name": "grayscale"}

    # Missing required info asks clarification instead of guessing blindly
    unclear = rec.recognize(InputNormalizer.normalize("opacity"))
    assert len(unclear) == 1
    assert unclear[0].needs_clarification is True
    assert unclear[0].clarification_en


def test_layer5_capability_registry_completeness_and_safety():
    reg = CapabilityRegistry.instance()
    assert reg.has("cap.layer.create")
    assert reg.has("cap.transform.crop")
    assert reg.has("cap.image.remove_background")
    # Zero arbitrary code/shell execution capabilities
    for cap in reg.list_all():
        assert "exec" not in cap.capability_id
        assert "shell" not in cap.capability_id
    schemas = reg.list_tool_schemas()
    assert len(schemas) == len(reg.list_all())
    assert all(s["type"] == "function" for s in schemas)


def test_layer4_context_manager_anaphora_ambiguity_and_privacy(qapp):
    doc = Document()
    doc.new_document(100, 100)
    lay_a = doc.add_layer(name="Overlay")
    doc.add_layer(name="Overlay")

    cm = ContextManager()
    cm.last_referenced_layer_id = lay_a.id
    cm.last_referenced_layer_name = lay_a.name

    ctx = cm.build_context(doc)
    restricted = cm.export_restricted_snapshot(ctx)
    assert "filepath" not in restricted
    assert restricted["layer_count"] == 3

    # Anaphora resolution ("شفافیتش رو 40% کن" targets lay_a at index 1)
    anaph_intent = RecognizedIntent("cap.layer.set_opacity", {"opacity_percent": 40.0}, anaphora_target=True)
    resolved = cm.resolve_intents([anaph_intent], ctx, document=doc)
    assert resolved[0].params.get("layer_index") == 1

    # Ambiguity resolution when two layers share the same name
    ambig_intent = RecognizedIntent("cap.layer.delete", {"layer_name": "Overlay"})
    resolved_ambig = cm.resolve_intents([ambig_intent], ctx, document=doc)
    assert resolved_ambig[0].needs_clarification is True
    assert "Multiple layers" in resolved_ambig[0].clarification_en


def test_layer6_planner_transaction_and_confirmation_flags(qapp):
    planner = ActionPlanner()
    ctx = ContextManager().build_context(None)

    plan_multi = planner.build_plan(
        [
            RecognizedIntent("cap.layer.create", {"name": "FX"}),
            RecognizedIntent("cap.filter.apply", {"filter_name": "blur"}),
        ],
        ctx,
        LanguageCode.EN,
    )
    assert plan_multi.use_transaction is True
    assert len(plan_multi.steps) == 2
    assert plan_multi.steps[1].depends_on == [plan_multi.steps[0].step_id]

    plan_del = planner.build_plan([RecognizedIntent("cap.layer.delete", {})], ctx, LanguageCode.EN)
    assert plan_del.requires_confirmation is True


def test_layer7_permission_validator_rejects_unregistered_out_of_bounds_and_disabled(qapp):
    doc = Document()
    doc.new_document(100, 100)
    validator = PermissionValidator()

    # Unknown capability
    bad_plan = ExecutionPlan(steps=[PlanStep("s1", "cap.system.run_shell", {})])
    res_bad = validator.validate_plan(bad_plan, doc)
    assert not res_bad.valid

    # Invalid crop out of bounds
    bad_crop = ExecutionPlan(steps=[PlanStep("s1", "cap.transform.crop", {"x1": 150, "y1": 150, "x2": 200, "y2": 200})])
    assert not validator.validate_plan(bad_crop, doc).valid

    # Permission disabled
    filter_plan = ExecutionPlan(steps=[PlanStep("s1", "cap.filter.apply", {"filter_name": "blur"})])
    perms = AgentPermissions(allow_filters=False)
    res_perm = validator.validate_plan(filter_plan, doc, permissions=perms)
    assert not res_perm.valid

    # Cannot delete the sole remaining layer
    del_plan = ExecutionPlan(steps=[PlanStep("s1", "cap.layer.delete", {})])
    assert not validator.validate_plan(del_plan, doc).valid


def test_layer8_executor_and_layer9_verifier_atomic_rollback(qapp):
    doc = Document()
    doc.new_document(60, 60)
    assert len(doc.layers) == 1

    # Multi-step plan where step 2 raises / fails triggers atomic rollback via HistoryManager
    bad_multi_plan = ExecutionPlan(
        use_transaction=True,
        summary_en="Add layer then failing step",
        steps=[
            PlanStep("s1", "cap.layer.create", {"name": "Temp"}),
            PlanStep("s2", "cap.nonexistent.boom", {}),
        ],
    )
    adapter = ExecutionAdapter()
    verifier = ResultVerifier()
    before = verifier.capture_state(doc)
    results, rolled_back, err_en, err_fa = adapter.execute_plan(bad_multi_plan, doc)
    after = verifier.capture_state(doc)
    outcome = verifier.verify(bad_multi_plan, results, before, after, rolled_back, err_en, err_fa, doc)

    assert rolled_back is True
    assert outcome.status == IntentStatus.FAILED
    assert outcome.rolled_back is True
    assert len(doc.layers) == 1  # Temp layer was rolled back cleanly
    assert doc.history.undo_count == 0
    assert doc.history.is_clean is True


def test_layer1_conversation_clarification_and_cancel(qapp):
    doc = Document()
    doc.new_document(80, 80)
    cm = ConversationManager()

    # Step 1 asks clarification
    r1 = cm.process_message("opacity", doc)
    assert r1.status == IntentStatus.NEEDS_CLARIFICATION

    # Step 2 answers clarification
    r2 = cm.process_message("40%", doc)
    assert r2.status == IntentStatus.COMPLETED
    assert pytest.approx(doc.active_layer.opacity, 0.01) == 0.40

    # Cancelled event stops execution cleanly
    ev = threading.Event()
    ev.set()
    r3 = cm.process_message("add layer", doc, cancel_event=ev)
    assert r3.status == IntentStatus.CANCELLED
    assert len(doc.layers) == 1
