# parto/intent/executor.py
"""
Parto Multi-Layer Intent System — Layer 8: Execution Adapter
Routes every validated PlanStep strictly through Parto's Architecture 2.0 domain
subsystems (Document, DocumentController, HistoryManager, Canvas, BrushTool),
dynamic registry handlers, and ImageWorkflowCoordinator (for non-destructive previews).
Supports atomic multi-step rollback via HistoryManager.transaction() and cancellation.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import threading
from typing import Any, Dict, List, Optional, Tuple

from .image_gen.workflow import ImageWorkflowCoordinator
from .models import ExecutionPlan, PlanExecutionStatus, PlanStep, StepExecutionResult
from .registry import CapabilityRegistry, get_capability_registry


class _PlanCancelledError(RuntimeError):
    """Internal control-flow exception triggering transaction rollback."""


class _StepFailedError(RuntimeError):
    """Internal control-flow exception triggering transaction rollback."""

    def __init__(self, msg_en: str, msg_fa: str):
        super().__init__(msg_en)
        self.msg_en = msg_en
        self.msg_fa = msg_fa


class ExecutionAdapter:
    """Layer 8 processor: executes validated ExecutionPlan steps cleanly on the domain."""

    def __init__(
        self,
        registry: Optional[CapabilityRegistry] = None,
        image_workflow: Optional[ImageWorkflowCoordinator] = None,
    ):
        self.registry = registry or get_capability_registry()
        self.image_workflow = image_workflow or ImageWorkflowCoordinator()
        self._step_idempotency_cache: Dict[str, StepExecutionResult] = {}
        self._plan_idempotency_cache: Dict[str, Tuple[List[StepExecutionResult], bool, Optional[str], Optional[str]]] = {}

    def _cache_step_result(self, key: str, result: StepExecutionResult) -> None:
        if not key:
            return
        if len(self._step_idempotency_cache) >= 256:
            oldest = next(iter(self._step_idempotency_cache))
            self._step_idempotency_cache.pop(oldest, None)
        self._step_idempotency_cache[key] = result

    def _cache_plan_outcome(
        self,
        key: str,
        outcome: Tuple[List[StepExecutionResult], bool, Optional[str], Optional[str]],
    ) -> None:
        if not key:
            return
        if len(self._plan_idempotency_cache) >= 128:
            oldest = next(iter(self._plan_idempotency_cache))
            self._plan_idempotency_cache.pop(oldest, None)
        self._plan_idempotency_cache[key] = outcome

    def execute_plan(
        self,
        plan: ExecutionPlan,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[List[StepExecutionResult], bool, Optional[str], Optional[str]]:
        """
        Execute plan steps in topological DAG order. Returns (step_results, rolled_back, error_en, error_fa).
        When plan.use_transaction is True, executes inside document.history.transaction()
        so any step error or cancellation rolls back every prior mutation atomically.
        In non-transactional DAG execution, failed steps propagate SKIPPED to dependents
        while permitting independent branches to run.
        """
        results: List[StepExecutionResult] = []
        if document is None:
            return results, False, "No document instance available.", "هیچ سندی در دسترس نیست."

        plan_ikey = getattr(plan, "idempotency_key", "") or ""
        if plan_ikey and plan_ikey in self._plan_idempotency_cache:
            return self._plan_idempotency_cache[plan_ikey]

        from .planner import ActionPlanner

        try:
            ordered_steps = ActionPlanner.topological_sort(plan.steps)
        except ValueError as exc:
            plan.status = PlanExecutionStatus.FAILED
            return results, False, str(exc), f"ساختار وابستگی طرح اجرا نامعتبر است: {exc}"

        plan.status = PlanExecutionStatus.RUNNING

        if plan.use_transaction and hasattr(document, "history"):
            try:
                with document.history.transaction(plan.summary_en or "Intent Plan"):
                    for step in ordered_steps:
                        if cancel_event is not None and cancel_event.is_set():
                            step.status = PlanExecutionStatus.CANCELLED
                            raise _PlanCancelledError("Operation cancelled by user.")
                        step.status = PlanExecutionStatus.RUNNING
                        s_ikey = getattr(step, "idempotency_key", "") or ""
                        if s_ikey and s_ikey in self._step_idempotency_cache:
                            res = self._step_idempotency_cache[s_ikey]
                        else:
                            res = self._execute_step(step, document, canvas, brush_tool, cancel_event=cancel_event)
                            if res.success and s_ikey:
                                self._cache_step_result(s_ikey, res)
                        results.append(res)
                        step.status = PlanExecutionStatus.COMPLETED if res.success else PlanExecutionStatus.FAILED
                        if not res.success:
                            raise _StepFailedError(res.message_en, res.message_fa)
                if hasattr(document, "invalidate_composite"):
                    document.invalidate_composite()
                plan.status = PlanExecutionStatus.COMPLETED
                outcome = (results, False, None, None)
                if plan_ikey:
                    self._cache_plan_outcome(plan_ikey, outcome)
                return outcome
            except _PlanCancelledError:
                plan.status = PlanExecutionStatus.CANCELLED
                if hasattr(document, "invalidate_composite"):
                    document.invalidate_composite()
                return results, True, "Execution cancelled; changes rolled back.", "اجرا لغو شد و تغییرات بازگردانده شدند."
            except _StepFailedError as exc:
                plan.status = PlanExecutionStatus.ROLLED_BACK
                if hasattr(document, "invalidate_composite"):
                    document.invalidate_composite()
                return results, True, exc.msg_en, exc.msg_fa
            except Exception as exc:
                plan.status = PlanExecutionStatus.ROLLED_BACK
                if hasattr(document, "invalidate_composite"):
                    document.invalidate_composite()
                return results, True, f"Execution failed and rolled back: {exc}", f"خطا در اجرا؛ تغییرات بازگردانده شدند: {exc}"

        # Non-transactional DAG execution with dependency failure propagation & independent branch continuation
        failed_or_skipped: set[str] = set()
        first_err_en: Optional[str] = None
        first_err_fa: Optional[str] = None

        for step in ordered_steps:
            if cancel_event is not None and cancel_event.is_set():
                step.status = PlanExecutionStatus.CANCELLED
                plan.status = PlanExecutionStatus.CANCELLED
                return results, False, "Execution cancelled by user.", "عملیات توسط کاربر لغو شد."

            bad_deps = [d for d in step.depends_on if d in failed_or_skipped]
            if bad_deps:
                step.status = PlanExecutionStatus.SKIPPED
                failed_or_skipped.add(step.step_id)
                results.append(
                    StepExecutionResult(
                        step_id=step.step_id,
                        capability_id=step.capability_id,
                        success=False,
                        message_en=f"Skipped because prerequisite step '{bad_deps[0]}' did not succeed.",
                        message_fa=f"به دلیل ناموفق بودن مرحله پیش‌نیاز ({bad_deps[0]}) صرف‌نظر شد.",
                        data={"skipped": True, "failed_dependencies": bad_deps},
                    )
                )
                continue

            try:
                step.status = PlanExecutionStatus.RUNNING
                s_ikey = getattr(step, "idempotency_key", "") or ""
                if s_ikey and s_ikey in self._step_idempotency_cache:
                    res = self._step_idempotency_cache[s_ikey]
                else:
                    res = self._execute_step(step, document, canvas, brush_tool, cancel_event=cancel_event)
                    if res.success and s_ikey:
                        self._cache_step_result(s_ikey, res)
                results.append(res)
                if res.success:
                    step.status = PlanExecutionStatus.COMPLETED
                else:
                    step.status = PlanExecutionStatus.FAILED
                    failed_or_skipped.add(step.step_id)
                    if first_err_en is None:
                        first_err_en = res.message_en
                        first_err_fa = res.message_fa
            except Exception as exc:
                step.status = PlanExecutionStatus.FAILED
                failed_or_skipped.add(step.step_id)
                err_str = str(exc)
                if first_err_en is None:
                    first_err_en = err_str
                    first_err_fa = f"خطا در اجرای عملیات: {err_str}"
                results.append(
                    StepExecutionResult(
                        step_id=step.step_id,
                        capability_id=step.capability_id,
                        success=False,
                        message_en=err_str,
                        message_fa=f"خطا: {err_str}",
                    )
                )

        if failed_or_skipped:
            any_ok = any(r.success for r in results)
            plan.status = PlanExecutionStatus.PARTIAL if any_ok else PlanExecutionStatus.FAILED
            return results, False, first_err_en or "One or more steps failed.", first_err_fa or "یک یا چند مرحله ناموفق بود."

        plan.status = PlanExecutionStatus.COMPLETED
        outcome = (results, False, None, None)
        if plan_ikey:
            self._cache_plan_outcome(plan_ikey, outcome)
        return outcome

    def _execute_step(
        self,
        step: PlanStep,
        document: Any,
        canvas: Optional[Any],
        brush_tool: Optional[Any],
        cancel_event: Optional[threading.Event] = None,
    ) -> StepExecutionResult:
        cid = step.capability_id
        p = step.params

        # 0. Dynamic custom handler registered on CapabilityRegistry takes precedence
        custom_handler = self.registry.get_handler(cid)
        if custom_handler is not None:
            return custom_handler(step, document, canvas, brush_tool)

        # 1. Generative Create / Edit / Inpaint / Import Preview capabilities
        if cid == "cap.image.generate":
            art, err_en, err_fa, cancelled = self.image_workflow.run_create(p, document=document, cancel_event=cancel_event)
            if cancelled:
                return StepExecutionResult(step.step_id, cid, False, err_en or "Cancelled.", err_fa or "لغو شد.")
            if art is None:
                return StepExecutionResult(step.step_id, cid, False, err_en or "Generation failed.", err_fa or "تولید تصویر ناموفق بود.")
            return StepExecutionResult(
                step.step_id,
                cid,
                True,
                f"Generated image preview ({art.width}x{art.height}). Review and choose Import as Layer or New Document.",
                f"پیش‌نمایش تصویر تولید شد ({art.width}×{art.height}). می‌توانید به عنوان لایه یا سند جدید وارد کنید.",
                {"preview_id": art.preview_id, "preview_artifact": art},
            )

        if cid == "cap.image.edit":
            art, err_en, err_fa, cancelled = self.image_workflow.run_edit(p, document=document, canvas=canvas, cancel_event=cancel_event)
            if cancelled:
                return StepExecutionResult(step.step_id, cid, False, err_en or "Cancelled.", err_fa or "لغو شد.")
            if art is None:
                return StepExecutionResult(step.step_id, cid, False, err_en or "Edit preview failed.", err_fa or "پیش‌نمایش ویرایش ناموفق بود.")
            return StepExecutionResult(
                step.step_id,
                cid,
                True,
                f"Edited preview ready ({art.width}x{art.height}). Compare with original before importing.",
                f"پیش‌نمایش ویرایش تصویر آماده است ({art.width}×{art.height}). قبل از ورود می‌توانید با نسخه اصلی مقایسه کنید.",
                {"preview_id": art.preview_id, "preview_artifact": art},
            )

        if cid == "cap.image.inpaint":
            art, err_en, err_fa, cancelled = self.image_workflow.run_inpaint(p, document=document, canvas=canvas, cancel_event=cancel_event)
            if cancelled:
                return StepExecutionResult(step.step_id, cid, False, err_en or "Cancelled.", err_fa or "لغو شد.")
            if art is None:
                return StepExecutionResult(step.step_id, cid, False, err_en or "Inpaint preview failed.", err_fa or "بازسازی محدوده ناموفق بود.")
            return StepExecutionResult(
                step.step_id,
                cid,
                True,
                f"Inpaint preview ready ({art.width}x{art.height}). Review before importing.",
                f"پیش‌نمایش بازسازی محدوده انتخابی آماده است ({art.width}×{art.height}).",
                {"preview_id": art.preview_id, "preview_artifact": art},
            )

        if cid == "cap.image.import_generated":
            ok, msg_en, msg_fa, data = self.image_workflow.import_preview_into_document(
                preview_id=str(p.get("preview_id", "")),
                document=document,
                target_mode=p.get("target_mode"),
                layer_name=p.get("layer_name"),
            )
            return StepExecutionResult(step.step_id, cid, ok, msg_en, msg_fa, data)

        # 2. Classic Document / History / Layer / Transform / Filter / Adjust / Brush / View / Selection
        if cid == "cap.document.new":
            w = int(p.get("width", 1920))
            h = int(p.get("height", 1080))
            document.new_document(width=w, height=h)
            if canvas is not None and hasattr(canvas, "zoom_fit"):
                canvas.zoom_fit()
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Created new canvas ({w}x{h}).",
                f"بوم جدید با ابعاد {w}×{h} ایجاد شد.",
                {"width": w, "height": h},
            )

        if cid == "cap.document.info":
            info = {
                "width": document.width,
                "height": document.height,
                "layer_count": len(document.layers),
                "active_layer": getattr(document.active_layer, "name", "-"),
            }
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Canvas: {info['width']}x{info['height']} px, {info['layer_count']} layer(s), active: '{info['active_layer']}'.",
                f"ابعاد بوم: {info['width']}×{info['height']} پیکسل، {info['layer_count']} لایه، لایه فعال: «{info['active_layer']}».",
                info,
            )

        if cid == "cap.history.undo":
            ok = bool(document.undo())
            return StepExecutionResult(
                step.step_id, cid, ok,
                "Undid last action." if ok else "Nothing to undo.",
                "آخرین عملیات واگرد شد." if ok else "عملیاتی برای واگرد وجود ندارد.",
            )

        if cid == "cap.history.redo":
            ok = bool(document.redo())
            return StepExecutionResult(
                step.step_id, cid, ok,
                "Redid action." if ok else "Nothing to redo.",
                "عملیات دوباره انجام شد." if ok else "عملیاتی برای انجام دوباره وجود ندارد.",
            )

        if cid == "cap.layer.create":
            name = p.get("name")
            lay = document.add_layer(name=name)
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Added layer '{lay.name}'.",
                f"لایه «{lay.name}» اضافه شد.",
                {"layer_id": lay.id, "layer_name": lay.name},
            )

        if cid == "cap.layer.delete":
            idx = self._resolve_layer_index(document, p)
            if idx is not None and 0 <= idx < len(document.layers):
                lay = document.layers[idx]
                ok = bool(document.remove_layer_by_id(lay.id, push_history=True))
                deleted_name = lay.name
            else:
                active = document.active_layer
                deleted_name = getattr(active, "name", "Layer")
                ok = bool(document.remove_active_layer())
            return StepExecutionResult(
                step.step_id, cid, ok,
                f"Deleted layer '{deleted_name}'." if ok else "Could not delete layer.",
                f"لایه «{deleted_name}» حذف شد." if ok else "حذف لایه انجام نشد.",
            )

        if cid == "cap.layer.duplicate":
            idx = self._resolve_layer_index(document, p)
            if idx is not None and 0 <= idx < len(document.layers):
                document.set_active_layer_index(idx)
            dup = document.duplicate_active_layer()
            ok = dup is not None
            return StepExecutionResult(
                step.step_id, cid, ok,
                f"Duplicated layer as '{dup.name}'." if ok else "Could not duplicate layer.",
                f"لایه با نام «{dup.name}» تکثیر شد." if ok else "تکثیر لایه انجام نشد.",
                {"layer_id": getattr(dup, "id", None)},
            )

        if cid == "cap.layer.rename":
            idx = self._resolve_layer_index(document, p)
            if idx is None:
                idx = document.active_layer_index
            new_name = str(p.get("new_name", "")).strip()
            ok = bool(document.controller.rename_layer(
                idx,
                new_name,
                target_object=document,
                restore_callback=document._restore_snapshot,
            ))
            return StepExecutionResult(
                step.step_id, cid, ok,
                f"Renamed layer to '{new_name}'." if ok else "Layer rename skipped or invalid.",
                f"نام لایه به «{new_name}» تغییر یافت." if ok else "تغییر نام لایه انجام نشد.",
            )

        if cid == "cap.layer.select":
            idx = self._resolve_layer_index(document, p)
            if idx is None or not (0 <= idx < len(document.layers)):
                return StepExecutionResult(
                    step.step_id, cid, False,
                    "Target layer not found.",
                    "لایه مورد نظر پیدا نشد.",
                )
            document.set_active_layer_index(idx)
            lay = document.layers[idx]
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Selected layer '{lay.name}' (index {idx}).",
                f"لایه «{lay.name}» (شماره {idx}) انتخاب شد.",
            )

        if cid == "cap.layer.move_up":
            idx = self._resolve_layer_index(document, p)
            if idx is not None and 0 <= idx < len(document.layers):
                document.set_active_layer_index(idx)
            ok = bool(document.move_layer_up())
            return StepExecutionResult(
                step.step_id, cid, ok,
                "Moved layer up." if ok else "Layer cannot move higher.",
                "لایه به بالا منتقل شد." if ok else "امکان انتقال لایه به بالا وجود ندارد.",
            )

        if cid == "cap.layer.move_down":
            idx = self._resolve_layer_index(document, p)
            if idx is not None and 0 <= idx < len(document.layers):
                document.set_active_layer_index(idx)
            ok = bool(document.move_layer_down())
            return StepExecutionResult(
                step.step_id, cid, ok,
                "Moved layer down." if ok else "Layer cannot move lower.",
                "لایه به پایین منتقل شد." if ok else "امکان انتقال لایه به پایین وجود ندارد.",
            )

        if cid == "cap.layer.merge_down":
            ok = bool(document.merge_down())
            return StepExecutionResult(
                step.step_id, cid, ok,
                "Merged layer down." if ok else "Could not merge layer down.",
                "لایه با لایه پایینی ادغام شد." if ok else "ادغام لایه انجام نشد.",
            )

        if cid == "cap.layer.set_visibility":
            idx = self._resolve_layer_index(document, p)
            if idx is None:
                idx = document.active_layer_index
            if not (0 <= idx < len(document.layers)):
                return StepExecutionResult(step.step_id, cid, False, "Invalid layer index.", "شماره لایه نامعتبر است.")
            vis = p.get("visible")
            target_vis = (not document.layers[idx].visible) if vis is None else bool(vis)
            document.set_layer_visible(idx, target_vis)
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Layer '{document.layers[idx].name}' is now {'visible' if target_vis else 'hidden'}.",
                f"لایه «{document.layers[idx].name}» اکنون {'نمایش داده می‌شود' if target_vis else 'مخفی شد'}.",
            )

        if cid == "cap.layer.set_opacity":
            idx = self._resolve_layer_index(document, p)
            if idx is None:
                idx = document.active_layer_index
            if not (0 <= idx < len(document.layers)):
                return StepExecutionResult(step.step_id, cid, False, "Invalid layer index.", "شماره لایه نامعتبر است.")
            pct = float(p.get("opacity_percent", 100.0))
            document.set_layer_opacity(idx, pct / 100.0, record_history=True)
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Set '{document.layers[idx].name}' opacity to {pct:g}%.",
                f"شفافیت لایه «{document.layers[idx].name}» روی {pct:g}٪ تنظیم شد.",
            )

        if cid == "cap.transform.rotate":
            direction = p.get("direction", "cw")
            if direction == "180":
                document.rotate_180_document()
                return StepExecutionResult(step.step_id, cid, True, "Rotated 180°.", "تصویر ۱۸۰ درجه چرخید.")
            cw = direction != "ccw"
            document.rotate_document(clockwise=cw)
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Rotated 90° {'clockwise' if cw else 'counter-clockwise'}.",
                f"تصویر ۹۰ درجه {'ساعتگرد' if cw else 'پادساعتگرد'} چرخید.",
            )

        if cid == "cap.transform.flip":
            axis = p.get("axis", "horizontal")
            if axis == "vertical":
                document.flip_vertical_document()
                return StepExecutionResult(step.step_id, cid, True, "Flipped vertically.", "تصویر به صورت عمودی قرینه شد.")
            document.flip_horizontal_document()
            return StepExecutionResult(step.step_id, cid, True, "Flipped horizontally.", "تصویر به صورت افقی قرینه شد.")

        if cid == "cap.transform.resize":
            if p.get("width") is not None and p.get("height") is not None:
                nw, nh = int(p["width"]), int(p["height"])
            else:
                pct = float(p.get("scale_percent", 100.0)) / 100.0
                nw = max(1, int(round(document.width * pct)))
                nh = max(1, int(round(document.height * pct)))
            document.resize_document(nw, nh)
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Resized canvas to {document.width}x{document.height}.",
                f"اندازه بوم به {document.width}×{document.height} تغییر یافت.",
                {"width": document.width, "height": document.height},
            )

        if cid == "cap.transform.crop":
            rect = (int(p["x1"]), int(p["y1"]), int(p["x2"]), int(p["y2"]))
            before_count = document.history.undo_count
            document.crop_document(rect)
            ok = (
                document.history.undo_count > before_count
                or document.history.is_in_transaction
            )
            return StepExecutionResult(
                step.step_id, cid, ok,
                f"Cropped canvas to {document.width}x{document.height}." if ok else "Crop failed.",
                f"بوم به ابعاد {document.width}×{document.height} برش خورد." if ok else "برش تصویر انجام نشد.",
            )

        if cid == "cap.filter.apply":
            fname = str(p["filter_name"])
            document.apply_filter(fname)
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Applied '{fname}' filter to active layer.",
                f"فیلتر «{fname}» روی لایه فعال اعمال شد.",
            )

        if cid == "cap.adjust.color":
            br = float(p.get("brightness", 1.0))
            co = float(p.get("contrast", 1.0))
            sa = float(p.get("saturation", 1.0))
            sh = float(p.get("sharpness", 1.0))
            document.apply_color_adjustments(brightness=br, contrast=co, saturation=sa, sharpness=sh)
            return StepExecutionResult(
                step.step_id, cid, True,
                "Applied color adjustments.",
                "تنظیمات رنگ و نور اعمال شد.",
            )

        if cid == "cap.image.remove_background":
            tol = int(p.get("tolerance", 28))
            feather = int(p.get("feather_radius", 2))
            document.remove_background(tolerance=tol, feather_radius=feather)
            return StepExecutionResult(
                step.step_id, cid, True,
                "Removed background from active layer.",
                "پس‌زمینه از لایه فعال حذف شد.",
            )

        if cid == "cap.brush.configure":
            if brush_tool is None:
                return StepExecutionResult(step.step_id, cid, False, "Brush tool unavailable.", "ابزار قلم‌مو در دسترس نیست.")
            if p.get("size") is not None:
                brush_tool.set_size(int(p["size"]))
            if p.get("opacity_percent") is not None:
                brush_tool.set_opacity(float(p["opacity_percent"]) / 100.0)
            if p.get("hardness_percent") is not None:
                brush_tool.set_hardness(float(p["hardness_percent"]) / 100.0)
            if p.get("is_eraser") is not None:
                brush_tool.set_is_eraser(bool(p["is_eraser"]))
            if p.get("color"):
                hex_str = str(p["color"]).lstrip("#")
                r = int(hex_str[0:2], 16)
                g = int(hex_str[2:4], 16)
                b = int(hex_str[4:6], 16)
                a = int(hex_str[6:8], 16) if len(hex_str) == 8 else 255
                brush_tool.set_color((r, g, b, a))
            if canvas is not None and hasattr(brush_tool, "_sync_brush_bar"):
                brush_tool._sync_brush_bar(canvas)
            return StepExecutionResult(
                step.step_id, cid, True,
                "Updated brush settings.",
                "تنظیمات قلم‌مو به‌روزرسانی شد.",
            )

        if cid == "cap.view.zoom":
            if canvas is None:
                return StepExecutionResult(step.step_id, cid, False, "Canvas unavailable.", "بوم در دسترس نیست.")
            mode = p.get("mode", "fit")
            if mode == "in":
                canvas.zoom_in()
            elif mode == "out":
                canvas.zoom_out()
            elif mode == "actual":
                canvas.zoom_actual()
            else:
                canvas.zoom_fit()
            pct = int(round(canvas.zoom_factor * 100))
            return StepExecutionResult(
                step.step_id, cid, True,
                f"Zoom set to {pct}%.",
                f"بزرگنمایی روی {pct}٪ تنظیم شد.",
            )

        if cid == "cap.selection.modify":
            if canvas is None:
                return StepExecutionResult(step.step_id, cid, False, "Canvas unavailable.", "بوم در دسترس نیست.")
            mode = p.get("mode", "all")
            if mode == "all":
                ok = bool(canvas.select_all())
            elif mode == "deselect":
                ok = bool(canvas.deselect())
            else:
                ok = bool(canvas.invert_selection())
            return StepExecutionResult(
                step.step_id, cid, ok,
                f"Updated selection ({mode})." if ok else "Selection unchanged.",
                f"وضعیت انتخاب ({mode}) به‌روزرسانی شد." if ok else "تغییری در انتخاب ایجاد نشد.",
            )

        return StepExecutionResult(
            step.step_id, cid, False,
            f"Unsupported capability '{cid}'.",
            f"قابلیت «{cid}» پشتیبانی نمی‌شود.",
        )

    @staticmethod
    def _resolve_layer_index(document: Any, params: Dict[str, Any]) -> Optional[int]:
        if "layer_index" in params and params["layer_index"] is not None:
            return int(params["layer_index"])
        name = params.get("layer_name")
        if name:
            target = str(name).strip().lower()
            for i, lay in enumerate(getattr(document, "layers", [])):
                if getattr(lay, "name", "").strip().lower() == target:
                    return i
        return None
