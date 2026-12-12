# parto/intent/image_gen/workflow.py
"""
Parto Image Generation Infrastructure — Create, Edit & Inpaint Workflow Coordinator
Manages non-destructive generation previews, temp artifact lifecycle & cleanup,
structural image/MIME/memory validation, source document/mask PNG extraction,
and Architecture 2.0 History-tracked import into Parto.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import io
import mimetypes
import os
import tempfile
import threading
from typing import Any, Dict, List, Optional, Tuple
import uuid

from ..models import ImagePreviewArtifact
from ..security import is_safe_reference_file
from .base import ImageGenerationProvider
from .models import (
    ImageEditRequest,
    ImageGenRequest,
    ImageGenResult,
    ImageInpaintRequest,
    ImportTarget,
    ProgressCallback,
)
from .providers import (
    ALLOWED_IMAGE_MIMES,
    MAX_IMAGE_BYTES,
    MAX_IMAGE_PIXELS,
    NullImageProvider,
    encode_solid_rgba_png,
    validate_image_bytes,
)

MAX_IMPORT_DIMENSION = 4096


class ImageWorkflowCoordinator:
    """Orchestrates Create/Edit/Inpaint previews without mutating Document until user accepts."""

    def __init__(self, provider: Optional[ImageGenerationProvider] = None):
        self.provider: ImageGenerationProvider = provider or NullImageProvider()
        self._previews: Dict[str, ImagePreviewArtifact] = {}
        self._temp_files: List[str] = []
        self._lock = threading.RLock()

    def set_provider(self, provider: Optional[ImageGenerationProvider]) -> None:
        self.provider = provider or NullImageProvider()

    def get_preview(self, preview_id: str) -> Optional[ImagePreviewArtifact]:
        with self._lock:
            return self._previews.get(preview_id)

    def register_preview(self, artifact: ImagePreviewArtifact) -> None:
        with self._lock:
            self._previews[artifact.preview_id] = artifact
            if artifact.temp_path and artifact.temp_path not in self._temp_files:
                self._temp_files.append(artifact.temp_path)

    def cleanup_temp_files(self) -> None:
        with self._lock:
            for path in list(self._temp_files):
                try:
                    if path and os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass
            self._temp_files.clear()

    def reject_preview(self, preview_id: str) -> bool:
        with self._lock:
            art = self._previews.get(preview_id)
            if art is None:
                return False
            art.rejected = True
            if art.temp_path and os.path.exists(art.temp_path):
                try:
                    os.remove(art.temp_path)
                except OSError:
                    pass
                if art.temp_path in self._temp_files:
                    self._temp_files.remove(art.temp_path)
                art.temp_path = None
            return True

    def _persist_temp_preview(self, image_bytes: bytes, ext: str = "png") -> Optional[str]:
        safe_ext = ext if ext in ("png", "jpeg", "jpg", "webp") else "png"
        try:
            fd, path = tempfile.mkstemp(prefix="parto_preview_", suffix=f".{safe_ext}")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            with os.fdopen(fd, "wb") as fh:
                fh.write(image_bytes)
            with self._lock:
                self._temp_files.append(path)
            return path
        except OSError:
            return None

    def run_create(
        self,
        params: Dict[str, Any],
        document: Any = None,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> Tuple[Optional[ImagePreviewArtifact], Optional[str], Optional[str], bool]:
        if cancel_event is not None and cancel_event.is_set():
            return None, "Cancelled.", "لغو شد.", True

        prompt = str(params.get("prompt") or "").strip()
        if not prompt:
            return None, "Image prompt is empty.", "توضیح تصویر خالی است.", False

        caps = self.provider.get_capabilities()
        if self.provider.provider_id != "none" and not caps.supports_create:
            return (
                None,
                f"Provider '{self.provider.provider_id}' does not support image generation.",
                f"سرویس «{self.provider.provider_id}» از تولید تصویر پشتیبانی نمی‌کند.",
                False,
            )

        aspect_ratio = str(params.get("aspect_ratio") or "1:1")
        style = str(params.get("style") or "natural")
        target_mode = str(
            params.get("target_mode")
            or ("new_layer" if document and getattr(document, "has_image", False) else "new_document")
        )
        res_str = str(params.get("resolution") or "1024x1024")
        w, h = 1024, 1024
        if "x" in res_str:
            try:
                ps = res_str.lower().split("x", 1)
                w, h = int(ps[0]), int(ps[1])
            except ValueError:
                pass

        ref_bytes: Optional[bytes] = None
        ref_path = params.get("reference_image_path")
        if ref_path:
            if not isinstance(ref_path, str):
                return None, "Invalid reference image path.", "مسیر تصویر مرجع نامعتبر است.", False
            ok_ref, ref_resolved_or_err = is_safe_reference_file(ref_path)
            if not ok_ref:
                return None, ref_resolved_or_err, "فایل تصویر مرجع معتبر نیست یا یافت نشد.", False
            try:
                fsize = os.path.getsize(ref_resolved_or_err)
                if fsize <= 0 or fsize > MAX_IMAGE_BYTES:
                    return (
                        None,
                        f"Reference image size must be between 1 byte and {MAX_IMAGE_BYTES // (1024 * 1024)} MB.",
                        "حجم فایل تصویر مرجع خارج از محدوده مجاز است.",
                        False,
                    )
                with open(ref_resolved_or_err, "rb") as fh:
                    ref_bytes = fh.read(MAX_IMAGE_BYTES + 1)
                guessed_mime, _ = mimetypes.guess_type(ref_resolved_or_err)
                expected_mime = guessed_mime if guessed_mime in ALLOWED_IMAGE_MIMES else None
                validate_image_bytes(
                    ref_bytes,
                    expected_mime=expected_mime,
                    max_bytes=MAX_IMAGE_BYTES,
                    max_width=MAX_IMPORT_DIMENSION,
                    max_height=MAX_IMPORT_DIMENSION,
                    max_pixels=MAX_IMAGE_PIXELS,
                )
            except ValueError as exc:
                return None, f"Invalid reference image: {exc}", f"تصویر مرجع نامعتبر است: {exc}", False
            except OSError as exc:
                return None, f"Cannot read reference image: {exc}", f"خطا در خواندن تصویر مرجع: {exc}", False

        req = ImageGenRequest(
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            width=w,
            height=h,
            style=style,
            negative_prompt=str(params.get("negative_prompt") or ""),
            reference_image_bytes=ref_bytes,
        )
        res = self.provider.generate_image(req, cancel_event=cancel_event, progress_cb=progress_cb)
        return self._handle_gen_result(
            res=res,
            mode="create",
            prompt=prompt,
            style=style,
            aspect_ratio=aspect_ratio,
            recommended_target=target_mode,
        )

    def run_edit(
        self,
        params: Dict[str, Any],
        document: Any,
        canvas: Any = None,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> Tuple[Optional[ImagePreviewArtifact], Optional[str], Optional[str], bool]:
        if cancel_event is not None and cancel_event.is_set():
            return None, "Cancelled.", "لغو شد.", True

        prompt = str(params.get("prompt") or "").strip()
        if not prompt:
            return None, "Edit instruction is empty.", "دستور ویرایش خالی است.", False
        if document is None or not getattr(document, "has_image", False):
            return None, "An open document image is required for image editing.", "برای ویرایش تصویر باید یک سند باز باشد.", False

        caps = self.provider.get_capabilities()
        if self.provider.provider_id != "none" and not caps.supports_edit:
            return (
                None,
                f"Provider '{self.provider.provider_id}' does not support prompt-based image editing.",
                f"سرویس «{self.provider.provider_id}» از ویرایش تصویر پشتیبانی نمی‌کند.",
                False,
            )

        src_bytes, src_err_en, src_err_fa = self._export_document_png(document)
        if not src_bytes:
            return None, src_err_en, src_err_fa, False

        active_name = getattr(getattr(document, "active_layer", None), "name", None)
        req = ImageEditRequest(
            prompt=prompt,
            source_image_bytes=src_bytes,
            strength=float(params.get("strength", 0.65)),
            style=str(params.get("style") or "natural"),
            width=int(getattr(document, "width", 1024)),
            height=int(getattr(document, "height", 1024)),
        )
        res = self.provider.edit_image(req, cancel_event=cancel_event, progress_cb=progress_cb)
        return self._handle_gen_result(
            res=res,
            mode="edit",
            prompt=prompt,
            style=req.style,
            aspect_ratio="custom",
            recommended_target=ImportTarget.NEW_LAYER.value,
            source_layer_name=active_name,
            used_mask=False,
        )

    def run_inpaint(
        self,
        params: Dict[str, Any],
        document: Any,
        canvas: Any = None,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> Tuple[Optional[ImagePreviewArtifact], Optional[str], Optional[str], bool]:
        if cancel_event is not None and cancel_event.is_set():
            return None, "Cancelled.", "لغو شد.", True

        prompt = str(params.get("prompt") or "").strip()
        if not prompt:
            return None, "Inpaint prompt is empty.", "توضیح بازسازی خالی است.", False
        if document is None or not getattr(document, "has_image", False):
            return None, "An open document image is required for inpainting.", "برای بازسازی ناحیه انتخابی باید یک تصویر باز باشد.", False

        caps = self.provider.get_capabilities()
        if self.provider.provider_id != "none" and not caps.supports_inpaint:
            return (
                None,
                f"Provider '{self.provider.provider_id}' does not support mask-based inpainting.",
                f"سرویس «{self.provider.provider_id}» از بازسازی مبتنی بر ماسک پشتیبانی نمی‌کند.",
                False,
            )

        src_bytes, src_err_en, src_err_fa = self._export_document_png(document)
        if not src_bytes:
            return None, src_err_en, src_err_fa, False

        mask_bytes = self._export_mask_png(document, canvas)
        active_name = getattr(getattr(document, "active_layer", None), "name", None)
        req = ImageInpaintRequest(
            prompt=prompt,
            source_image_bytes=src_bytes,
            mask_image_bytes=mask_bytes,
            mask_feather=int(params.get("mask_feather", 8)),
            width=int(getattr(document, "width", 1024)),
            height=int(getattr(document, "height", 1024)),
        )
        res = self.provider.inpaint(req, cancel_event=cancel_event, progress_cb=progress_cb)
        return self._handle_gen_result(
            res=res,
            mode="inpaint",
            prompt=prompt,
            style="natural",
            aspect_ratio="custom",
            recommended_target=ImportTarget.NEW_LAYER.value,
            source_layer_name=active_name,
            used_mask=True,
        )

    def _handle_gen_result(
        self,
        res: ImageGenResult,
        mode: str,
        prompt: str,
        style: str,
        aspect_ratio: str,
        recommended_target: str,
        source_layer_name: Optional[str] = None,
        used_mask: bool = False,
    ) -> Tuple[Optional[ImagePreviewArtifact], Optional[str], Optional[str], bool]:
        if res.cancelled:
            return None, res.error_en or "Cancelled.", res.error_fa or "لغو شد.", True
        if not res.success or not res.image_bytes:
            return None, res.error_en or "Generation failed.", res.error_fa or "تولید تصویر ناموفق بود.", False

        try:
            fmt, w, h = validate_image_bytes(
                res.image_bytes,
                max_bytes=MAX_IMAGE_BYTES,
                max_width=MAX_IMPORT_DIMENSION,
                max_height=MAX_IMPORT_DIMENSION,
                max_pixels=MAX_IMAGE_PIXELS,
            )
        except ValueError as exc:
            return None, str(exc), f"فرمت یا ساختار تصویر نامعتبر است: {exc}", False

        if (w and w > MAX_IMPORT_DIMENSION) or (h and h > MAX_IMPORT_DIMENSION):
            return (
                None,
                f"Generated image ({w}x{h}) exceeds maximum allowed dimension ({MAX_IMPORT_DIMENSION}px).",
                f"ابعاد تصویر تولیدی ({w}×{h}) بیشتر از سقف مجاز ({MAX_IMPORT_DIMENSION}px) است.",
                False,
            )

        temp_path = self._persist_temp_preview(res.image_bytes, ext=fmt)
        art = ImagePreviewArtifact(
            preview_id=uuid.uuid4().hex[:10],
            mode=mode,
            prompt=prompt,
            style=style,
            width=w or res.width,
            height=h or res.height,
            aspect_ratio=aspect_ratio,
            provider_id=res.provider_id,
            model=res.model,
            image_bytes=res.image_bytes,
            image_format=fmt,
            temp_path=temp_path,
            source_layer_name=source_layer_name,
            used_mask=used_mask,
            recommended_target=recommended_target,
        )
        with self._lock:
            self._previews[art.preview_id] = art
        return art, None, None, False

    def import_preview_into_document(
        self,
        preview_id: str,
        document: Any,
        target_mode: Optional[str] = None,
        layer_name: Optional[str] = None,
    ) -> Tuple[bool, str, str, Dict[str, Any]]:
        """Commit an approved ImagePreviewArtifact via Document / HistoryManager non-destructively."""
        with self._lock:
            art = self._previews.get(preview_id)
        if art is None or art.rejected or not art.image_bytes:
            return False, "Preview artifact is missing or has been discarded.", "پیش‌نمایش تصویر یافت نشد یا حذف شده است.", {}
        if document is None:
            return False, "No document available for import.", "هیچ سندی برای ورود تصویر در دسترس نیست.", {}

        try:
            validate_image_bytes(
                art.image_bytes,
                max_bytes=MAX_IMAGE_BYTES,
                max_width=MAX_IMPORT_DIMENSION,
                max_height=MAX_IMPORT_DIMENSION,
                max_pixels=MAX_IMAGE_PIXELS,
            )
        except ValueError as exc:
            return False, f"Preview image failed integrity check: {exc}", f"بررسی سلامت تصویر پیش‌نمایش ناموفق بود: {exc}", {}

        mode = target_mode or art.recommended_target or ImportTarget.NEW_LAYER.value
        image_obj = self._decode_to_pil_or_bytes(art.image_bytes)
        chosen_name = (layer_name or f"AI: {art.prompt[:28]}").strip()

        if mode == ImportTarget.NEW_DOCUMENT.value or not getattr(document, "has_image", False):
            w = max(1, art.width or 1024)
            h = max(1, art.height or 1024)
            document.new_document(width=w, height=h, initial_image=image_obj)
            art.accepted = True
            return (
                True,
                f"Opened generated image in a new document ({w}x{h}).",
                f"تصویر تولیدشده در یک سند جدید ({w}×{h}) باز شد.",
                {"target_mode": "new_document", "width": w, "height": h},
            )

        lay = document.add_layer(image=image_obj, name=chosen_name)
        art.accepted = True
        return (
            True,
            f"Imported preview as new layer '{lay.name}'.",
            f"پیش‌نمایش به عنوان لایه جدید «{lay.name}» اضافه شد.",
            {"target_mode": "new_layer", "layer_id": getattr(lay, "id", None), "layer_name": getattr(lay, "name", chosen_name)},
        )

    @staticmethod
    def _decode_to_pil_or_bytes(image_bytes: bytes) -> Any:
        try:
            from PIL import Image  # type: ignore

            img = Image.open(io.BytesIO(image_bytes))
            return img.convert("RGBA")
        except ImportError:
            return image_bytes

    @staticmethod
    def _export_document_png(document: Any) -> Tuple[Optional[bytes], str, str]:
        try:
            comp = document.composite_image() if hasattr(document, "composite_image") else getattr(document, "image", None)
            if comp is not None and hasattr(comp, "save"):
                buf = io.BytesIO()
                comp.save(buf, format="PNG")
                return buf.getvalue(), "", ""
            # Fallback if a mock/headless document exposes png bytes directly
            raw = getattr(document, "png_bytes", None)
            if isinstance(raw, bytes) and raw:
                validate_image_bytes(raw)
                return raw, "", ""
        except Exception as exc:
            return None, f"Failed to snapshot document image: {exc}", f"خطا در تهیه تصویر فعلی سند: {exc}"
        return None, "Active document image buffer is unavailable.", "بافر تصویر سند فعال در دسترس نیست."

    @staticmethod
    def _export_mask_png(document: Any, canvas: Any = None) -> bytes:
        # Check if canvas or document provides an explicit mask PNG or bounds
        if canvas is not None and hasattr(canvas, "export_selection_mask_png"):
            raw = canvas.export_selection_mask_png()
            if isinstance(raw, bytes) and raw:
                return raw
        w = max(1, min(MAX_IMPORT_DIMENSION, int(getattr(document, "width", 512))))
        h = max(1, min(MAX_IMPORT_DIMENSION, int(getattr(document, "height", 512))))
        try:
            from PIL import Image  # type: ignore

            mask = Image.new("RGBA", (w, h), (0, 0, 0, 255))
            buf = io.BytesIO()
            mask.save(buf, format="PNG")
            return buf.getvalue()
        except ImportError:
            return encode_solid_rgba_png(1, 1, (0, 0, 0, 255))
