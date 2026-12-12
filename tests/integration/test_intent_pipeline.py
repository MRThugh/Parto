# tests/integration/test_intent_pipeline.py
"""
End-to-end integration tests for the Multi-Layer Intent System:
- Multi-step bilingual English / Persian / Mixed execution
- Confirmation gate approve & cancel behavior on destructive actions
- Full Undo / Redo parity via HistoryManager
- BrushTool & Canvas View/Selection integration
Author: Ali Kamrani (MRThugh)
"""

from parto.brush import BrushTool
from parto.editor.canvas import Canvas
from parto.editor.document import Document
from parto.intent import ConversationManager, IntentStatus


def test_e2e_persian_and_mixed_multi_step_with_undo_redo(qapp):
    doc = Document()
    doc.new_document(100, 80)
    cm = ConversationManager()

    # Mixed Persian + English multi-step pipeline
    outcome = cm.process_message(
        "لایه جدید به نام Sky بساز و فیلتر blur بذار و شفافیتش رو ۵۰٪ کن",
        doc,
    )
    assert outcome.status == IntentStatus.COMPLETED
    assert outcome.verified is True
    assert len(doc.layers) == 2
    assert doc.active_layer.name == "Sky"
    assert abs(doc.active_layer.opacity - 0.50) < 0.01

    # Grouped into a single transaction -> single undo restores back to 1 layer!
    assert doc.history.undo_count == 1
    assert doc.undo() is True
    assert len(doc.layers) == 1
    assert doc.redo() is True
    assert len(doc.layers) == 2
    assert doc.active_layer.name == "Sky"


def test_e2e_confirmation_gate_for_destructive_layer_delete_and_crop(qapp):
    doc = Document()
    doc.new_document(200, 120)
    doc.add_layer(name="Overlay")
    cm = ConversationManager()

    # Destructive action pauses for confirmation
    pending = cm.process_message("delete layer Overlay", doc)
    assert pending.status == IntentStatus.AWAITING_CONFIRMATION
    assert len(doc.layers) == 2

    # Cancelling keeps document untouched
    cancelled = cm.cancel_pending()
    assert cancelled.status == IntentStatus.CANCELLED
    assert len(doc.layers) == 2

    # Confirming executes and stays undoable
    pending2 = cm.process_message("حذف لایه", doc)
    assert pending2.status == IntentStatus.AWAITING_CONFIRMATION
    confirmed = cm.confirm_pending(doc)
    assert confirmed.status == IntentStatus.COMPLETED
    assert len(doc.layers) == 1
    assert doc.undo() is True
    assert len(doc.layers) == 2

    # Destructive crop with confirmation
    crop_pending = cm.process_message("crop 10 10 110 90", doc)
    assert crop_pending.status == IntentStatus.AWAITING_CONFIRMATION
    crop_done = cm.confirm_pending(doc)
    assert crop_done.status == IntentStatus.COMPLETED
    assert (doc.width, doc.height) == (100, 80)
    assert doc.undo() is True
    assert (doc.width, doc.height) == (200, 120)


def test_e2e_transforms_brush_and_canvas_selection(qapp):
    doc = Document()
    doc.new_document(120, 60)
    canvas = Canvas(doc)
    brush = BrushTool()
    cm = ConversationManager()

    r_rot = cm.process_message("rotate 90 cw", doc, canvas=canvas, brush_tool=brush)
    assert r_rot.status == IntentStatus.COMPLETED
    assert (doc.width, doc.height) == (60, 120)

    r_brush = cm.process_message("قلم‌مو را سایز ۱۸ کن", doc, canvas=canvas, brush_tool=brush)
    assert r_brush.status == IntentStatus.COMPLETED
    assert brush.size == 18

    r_sel = cm.process_message("select all", doc, canvas=canvas, brush_tool=brush)
    assert r_sel.status == IntentStatus.COMPLETED
    assert canvas.selection_state == "all"
