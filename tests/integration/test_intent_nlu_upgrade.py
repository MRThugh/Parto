# tests/integration/test_intent_nlu_upgrade.py
"""
Comprehensive Native Offline NLU & Real Execution Regression Tests:
- Natural & informal Persian phrasings (Phase 3.1)
- Conversational English phrasings & contractions (Phase 3.2)
- Mixed Persian + English commands (Phase 3.3)
- Multi-turn contextual resolution ("it", "that layer", "top layer", "previous layer")
- Confidence / ambiguity / unsupported capability separation
- Destructive confirmation gates & Undo/Redo parity
- Zero network / zero external AI dependency verification
Author: Ali Kamrani (MRThugh)
"""

import pytest

from parto.editor.document import Document
from parto.intent import ConversationManager, IntentStatus


def test_persian_natural_and_informal_commands_execute_real_ops(qapp):
    doc = Document()
    doc.new_document(200, 100)
    cm = ConversationManager()

    # 1. Layer creation variations (یه / تازه / درست کن / اضافه کن / می‌خوام)
    for phrase in (
        "یه لایه جدید بساز",
        "برام یه لایه تازه درست کن",
        "یه لایه اضافه کن",
        "لایه جدید می‌خوام",
    ):
        before = len(doc.layers)
        res = cm.process_message(phrase, doc)
        assert res.status == IntentStatus.COMPLETED, f"Failed on: {phrase} -> {res.message_en}"
        assert len(doc.layers) == before + 1

    # 2. Rename clarification then contextual follow-up with ZWNJ ("اسمشو بذار پس‌زمینه")
    res_ask = cm.process_message("اسم این لایه رو عوض کن", doc)
    assert res_ask.status == IntentStatus.NEEDS_CLARIFICATION

    res_rename = cm.process_message("اسمشو بذار پس‌زمینه", doc)
    assert res_rename.status == IntentStatus.COMPLETED
    assert doc.active_layer.name == "پس‌زمینه"

    # 3. Brightness informal comparative ("یکم روشن‌ترش کن")
    res_bright = cm.process_message("یکم روشن‌ترش کن", doc)
    assert res_bright.status == IntentStatus.COMPLETED

    # 4. Grayscale ("تصویر رو سیاه سفید کن")
    res_bw = cm.process_message("تصویر رو سیاه سفید کن", doc)
    assert res_bw.status == IntentStatus.COMPLETED

    # 5. Crop clarification ("برش بده")
    res_crop = cm.process_message("برش بده", doc)
    assert res_crop.status == IntentStatus.NEEDS_CLARIFICATION

    # 6. Resize smaller ("اندازه عکس رو کوچیک کن")
    prev_w, prev_h = doc.width, doc.height
    res_small = cm.process_message("اندازه عکس رو کوچیک کن", doc)
    assert res_small.status == IntentStatus.COMPLETED
    assert doc.width < prev_w and doc.height < prev_h

    # 7. Undo ("این تغییر رو برگردون") and Redo ("دوباره انجامش بده")
    res_undo = cm.process_message("این تغییر رو برگردون", doc)
    assert res_undo.status == IntentStatus.COMPLETED
    assert (doc.width, doc.height) == (prev_w, prev_h)

    res_redo = cm.process_message("دوباره انجامش بده", doc)
    assert res_redo.status == IntentStatus.COMPLETED
    assert doc.width < prev_w

    # 8. Hide top layer ("لایه بالایی رو مخفی کن")
    res_hide = cm.process_message("لایه بالایی رو مخفی کن", doc)
    assert res_hide.status == IntentStatus.COMPLETED
    assert doc.layers[-1].visible is False

    # 9. Delete active layer with informal phrase ("این لایه رو پاک کن") requires confirmation first
    layer_count_before = len(doc.layers)
    res_del = cm.process_message("این لایه رو پاک کن", doc)
    assert res_del.status == IntentStatus.AWAITING_CONFIRMATION
    assert len(doc.layers) == layer_count_before
    confirmed = cm.confirm_pending(doc)
    assert confirmed.status == IntentStatus.COMPLETED
    assert len(doc.layers) == layer_count_before - 1


def test_english_conversational_commands_and_contractions_execute_real_ops(qapp):
    doc = Document()
    doc.new_document(240, 120)
    cm = ConversationManager()

    # Create layer phrasings
    for phrase in (
        "Make me a new layer",
        "Add another layer",
        "Can you create a layer for me?",
    ):
        before = len(doc.layers)
        res = cm.process_message(phrase, doc)
        assert res.status == IntentStatus.COMPLETED, f"Failed on: {phrase} -> {res.message_en}"
        assert len(doc.layers) == before + 1

    # Contraction rename clarification & contextual rename
    r_ask = cm.process_message("Let's rename this layer", doc)
    assert r_ask.status == IntentStatus.NEEDS_CLARIFICATION

    r_ren = cm.process_message("Change its name to Background", doc)
    assert r_ren.status == IntentStatus.COMPLETED
    assert doc.active_layer.name == "Background"

    # Brighter & Black and white
    assert cm.process_message("Make the image brighter", doc).status == IntentStatus.COMPLETED
    assert cm.process_message("Turn this into black and white", doc).status == IntentStatus.COMPLETED

    # Resize smaller, undo, redo
    assert cm.process_message("Make the image smaller", doc).status == IntentStatus.COMPLETED
    assert doc.width < 240
    assert cm.process_message("Undo that", doc).status == IntentStatus.COMPLETED
    assert doc.width == 240
    assert cm.process_message("Do it again", doc).status == IntentStatus.COMPLETED
    assert doc.width < 240

    # Hide top layer
    assert cm.process_message("Hide the top layer", doc).status == IntentStatus.COMPLETED
    assert doc.layers[-1].visible is False

    # Delete with casual phrasing requires confirmation
    count_before = len(doc.layers)
    pending = cm.process_message("Get rid of this layer", doc)
    assert pending.status == IntentStatus.AWAITING_CONFIRMATION
    assert cm.confirm_pending(doc).status == IntentStatus.COMPLETED
    assert len(doc.layers) == count_before - 1


def test_mixed_persian_english_commands_execute_cleanly(qapp):
    doc = Document()
    doc.new_document(160, 100)
    cm = ConversationManager()

    r1 = cm.process_message("یه layer جدید بساز", doc)
    assert r1.status == IntentStatus.COMPLETED
    assert len(doc.layers) == 2

    r2 = cm.process_message("این لایه رو rename کن به Background", doc)
    assert r2.status == IntentStatus.COMPLETED
    assert doc.active_layer.name == "Background"

    r3 = cm.process_message("brightness رو یکم بیشتر کن", doc)
    assert r3.status == IntentStatus.COMPLETED

    r4 = cm.process_message("تصویر رو grayscale کن", doc)
    assert r4.status == IntentStatus.COMPLETED

    r5 = cm.process_message("لایه رو hide کن", doc)
    assert r5.status == IntentStatus.COMPLETED
    assert doc.active_layer.visible is False

    r6 = cm.process_message("سایز canvas رو تغییر بده", doc)
    assert r6.status == IntentStatus.NEEDS_CLARIFICATION

    r7 = cm.process_message("یه layer بساز و اسمشو بذار Sky", doc)
    assert r7.status == IntentStatus.COMPLETED
    assert doc.active_layer.name == "Sky"
    assert len(doc.layers) == 3


def test_contextual_followup_and_unsupported_vs_ambiguous_handling(qapp):
    doc = Document()
    doc.new_document(120, 120)
    cm = ConversationManager()

    # Multi-turn contextual chain
    assert cm.process_message("Create a new layer.", doc).status == IntentStatus.COMPLETED
    assert cm.process_message("Rename it to Sky.", doc).status == IntentStatus.COMPLETED
    assert doc.active_layer.name == "Sky"

    assert cm.process_message("Set its opacity to 50%.", doc).status == IntentStatus.COMPLETED
    assert doc.active_layer.opacity == pytest.approx(0.5, abs=0.01)

    assert cm.process_message("Move that layer down.", doc).status == IntentStatus.COMPLETED
    assert doc.layers[0].name == "Sky"

    # Switch to top layer, then hide previous layer (Sky)
    doc.set_active_layer_index(1)
    res_prev = cm.process_message("Hide the previous layer.", doc)
    assert res_prev.status == IntentStatus.COMPLETED
    assert doc.layers[0].visible is False

    # Unsupported feature is explicitly explained as unsupported (not NLU confusion)
    res_unsup = cm.process_message("Add text with a drop shadow and export as PDF", doc)
    assert res_unsup.status == IntentStatus.FAILED
    assert "not currently supported" in res_unsup.message_en.lower()

    res_unsup_fa = cm.process_message("یه متن اضافه کن", doc)
    assert res_unsup_fa.status == IntentStatus.FAILED
    assert "پشتیبانی" in res_unsup_fa.message_fa

    # Vague command asks clarification instead of guessing
    res_vague = cm.process_message("درستش کن", doc)
    assert res_vague.status == IntentStatus.NEEDS_CLARIFICATION


def test_medium_confidence_confirmation_and_strict_offline_independence(qapp, monkeypatch):
    from parto.intent.models import RecognizedIntent
    from parto.intent.providers import create_provider_from_preferences
    from parto.intent.security import AIPreferences

    # Ensure zero network calls occur in Native Offline mode
    def _forbid_network(*args, **kwargs):
        raise AssertionError("Network call attempted while External AI is disabled!")

    monkeypatch.setattr("parto.intent.providers.openai_compatible.urlopen", _forbid_network)

    prefs = AIPreferences(ai_enabled=False, provider_type="openai", endpoint_url="https://api.openai.com/v1", model="gpt-4o-mini")
    provider = create_provider_from_preferences(prefs)
    doc = Document()
    doc.new_document(100, 100)
    cm = ConversationManager(provider=provider)

    # Normal Persian/English/Mixed commands run offline with zero HTTP dependency
    assert cm.process_message("یه لایه جدید بساز", doc).status == IntentStatus.COMPLETED
    assert cm.process_message("Make it brighter", doc).status == IntentStatus.COMPLETED
    assert len(doc.layers) == 2

    # Medium-confidence (0.55 <= conf < 0.80) pauses and explains interpretation before mutating
    class _MediumConfProvider:
        name = "native"

        def recognize(self, norm, context_snapshot, registry, cancel_event=None):
            from parto.intent.providers.base import ProviderResponse
            return ProviderResponse(
                provider_name="native",
                intents=[RecognizedIntent("cap.transform.flip", {"axis": "horizontal"}, confidence=0.68, source_clause=norm.normalized_text)],
            )

    cm.set_provider(_MediumConfProvider())
    res = cm.process_message("flip it maybe", doc)
    assert res.status == IntentStatus.AWAITING_CONFIRMATION
    assert "68%" in res.message_en and "interpreted this as" in res.message_en.lower()
    done = cm.confirm_pending(doc)
    assert done.status == IntentStatus.COMPLETED

