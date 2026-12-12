# parto/intent/knowledge_base.py
"""
Parto Multi-Layer Intent System — Offline Knowledge Base
Extensible bilingual (English / Persian / Mixed) lexical knowledge base holding:
- Intent patterns, keywords, and weights
- Synonym & alias dictionaries
- Controlled typo correction vocabulary
- Design & editing terminology (aspect ratios, styles, resolutions, filters, colors)
- Parameter extraction rules & unsupported feature explanations
Adding new synonyms/aliases requires updating data structures here without touching core recognizer logic.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class IntentRule:
    """Declarative scoring rule mapping phrases/tokens to a capability."""
    capability_id: str
    domain_mode: str  # "create" | "edit" | "control"
    phrases_en: Tuple[str, ...] = ()
    phrases_fa: Tuple[str, ...] = ()
    required_any: Tuple[str, ...] = ()
    exclude_if_any: Tuple[str, ...] = ()
    base_score: float = 0.85
    priority: int = 50


class OfflineKnowledgeBase:
    """Extensible bilingual offline knowledge base for Parto Intent Recognition."""

    COLOR_NAME_MAP: Dict[str, str] = {
        "red": "#FF0000", "crimson": "#DC143C", "قرمز": "#FF0000", "سرخ": "#FF0000",
        "green": "#00CC44", "emerald": "#10B981", "سبز": "#00CC44",
        "blue": "#0066FF", "navy": "#1E3A8A", "sky": "#38BDF8", "ابی": "#0066FF", "آبی": "#0066FF",
        "black": "#000000", "dark": "#111111", "سیاه": "#000000", "مشکی": "#000000",
        "white": "#FFFFFF", "سفید": "#FFFFFF", "سپید": "#FFFFFF",
        "yellow": "#FFD500", "gold": "#F59E0B", "زرد": "#FFD500", "طلایی": "#F59E0B",
        "orange": "#FF7700", "نارنجی": "#FF7700",
        "purple": "#8833FF", "violet": "#7C3AED", "بنفش": "#8833FF",
        "pink": "#FF55AA", "magenta": "#EC4899", "صورتی": "#FF55AA",
        "cyan": "#00CCEE", "teal": "#14B8A6", "فیروزه": "#00CCEE", "فیروزه ای": "#00CCEE",
        "gray": "#808080", "grey": "#808080", "خاکستری": "#808080", "طوسی": "#808080",
    }

    ASPECT_RATIO_MAP: Dict[str, Tuple[str, int, int]] = {
        "1:1": ("1:1", 1024, 1024),
        "square": ("1:1", 1024, 1024),
        "مربع": ("1:1", 1024, 1024),
        "مربعی": ("1:1", 1024, 1024),
        "16:9": ("16:9", 1344, 768),
        "widescreen": ("16:9", 1344, 768),
        "عریض": ("16:9", 1344, 768),
        "سینمایی": ("16:9", 1344, 768),
        "9:16": ("9:16", 768, 1344),
        "vertical": ("9:16", 768, 1344),
        "portrait": ("9:16", 768, 1344),
        "استوری": ("9:16", 768, 1344),
        "عمودی": ("9:16", 768, 1344),
        "4:3": ("4:3", 1152, 896),
        "3:2": ("3:2", 1216, 832),
        "2:3": ("2:3", 832, 1216),
    }

    STYLE_MAP: Dict[str, str] = {
        "cinematic": "cinematic", "سینمایی": "cinematic",
        "photorealistic": "photorealistic", "realistic": "photorealistic", "photo": "photorealistic",
        "واقع گرایانه": "photorealistic", "واقعی": "photorealistic", "فتورئال": "photorealistic",
        "anime": "anime", "manga": "anime", "انیمه": "anime", "مانگا": "anime",
        "illustration": "illustration", "digital art": "digital_art", "تصویرسازی": "illustration", "دیجیتال آرت": "digital_art",
        "oil painting": "oil_painting", "painting": "oil_painting", "نقاشی": "oil_painting", "رنگ روغن": "oil_painting",
        "watercolor": "watercolor", "آبرنگ": "watercolor",
        "cyberpunk": "cyberpunk", "سایبرپانک": "cyberpunk",
        "sci-fi": "scifi", "scifi": "scifi", "futuristic": "scifi", "علمی تخیلی": "scifi", "آینده نگر": "scifi",
        "minimal": "minimalist", "minimalist": "minimalist", "مینیمال": "minimalist",
        "3d": "3d_render", "3d render": "3d_render", "سه بعدی": "3d_render",
        "sketch": "sketch", "طراحی مدادی": "sketch", "اسکچ": "sketch",
    }

    FILTER_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
        (
            "grayscale",
            (
                "grayscale", "greyscale", "black and white", "black & white", "b&w", "b/w", "bw",
                "monochrome", "desaturate completely", "سیاه سفید", "سیاه و سفید", "خاکستری", "تک رنگ", "بی رنگ",
            ),
        ),
        ("sepia", ("sepia", "vintage", "retro", "سپیا", "قدیمی", "قدیمیش", "نوستالژیک")),
        ("invert", ("invert color", "invert colors", "negative", "نگاتیو", "نگاتیوش", "معکوس رنگ", "معکوسش")),
        ("blur", ("blur", "blurry", "gaussian", "soften", "تار", "تارش", "محو", "محوش", "بلور", "بلورش")),
        ("sharpen", ("sharpen", "crisp", "تیز", "تیزش", "شارپ", "شارپش", "وضوح بیشتر")),
        ("edge_detect", ("edge detect", "edges", "find edges", "تشخیص لبه", "لبه ها", "لبه")),
        ("emboss", ("emboss", "برجسته", "برجسته اش", "برجسته‌اش")),
    )

    PERSIAN_ORDINALS: Dict[str, int] = {
        "اول": 0, "یکم": 0, "نخست": 0,
        "دوم": 1,
        "سوم": 2,
        "چهارم": 3,
        "پنجم": 4,
        "ششم": 5,
        "هفتم": 6,
        "هشتم": 7,
    }

    # Controlled typo normalization table for EN & FA command keywords
    CONTROLLED_TYPOS: Dict[str, str] = {
        "opactiy": "opacity",
        "opcity": "opacity",
        "opacit": "opacity",
        "transparancy": "opacity",
        "britness": "brightness",
        "brightnes": "brightness",
        "contast": "contrast",
        "saturaton": "saturation",
        "roatte": "rotate",
        "roate": "rotate",
        "rotat": "rotate",
        "horizantal": "horizontal",
        "horizontl": "horizontal",
        "vertcal": "vertical",
        "verticle": "vertical",
        "greayscale": "grayscale",
        "grayscle": "grayscale",
        "duplicat": "duplicate",
        "duplcate": "duplicate",
        "reszie": "resize",
        "canavs": "canvas",
        "layre": "layer",
        "layr": "layer",
        "generat": "generate",
        "genrate": "generate",
        "futuritsic": "futuristic",
        "شفا فیت": "شفافیت",
        "شفافيت": "شفافیت",
        "لایهه": "لایه",
        "لیر": "لایه",
        "کراف": "کراپ",
        "برش": "برش",
        "چرخش": "چرخش",
        "قرینه": "قرینه",
    }

    SYNONYM_MAP: Dict[str, Tuple[str, ...]] = {
        "opacity": ("opacity", "transparency", "alpha", "شفافیت", "کدری", "اوپسیتی", "اپسیتی"),
        "brightness": ("brightness", "luminance", "exposure", "light", "روشنایی", "نور", "روشن"),
        "layer": ("layer", "لایه", "لیر"),
        "create_image": (
            "generate image", "generate an image", "create image", "create an image",
            "make an image", "draw an image", "text to image", "imagine", "render",
            "تصویر بساز", "عکس بساز", "تولید تصویر", "تولید عکس", "یه تصویر", "یه عکس", "بکش", "خلق کن",
        ),
        "edit_image": (
            "inpaint", "generative fill", "transform image", "turn the sky", "add a", "replace",
            "تبدیل کن", "توی عکس اضافه کن", "آسمان عکس", "پس زمینه رو تغییر", "قسمت انتخاب شده",
        ),
    }

    # Creative prompt wrapper prefixes stripped cleanly while preserving user prompt text
    CREATE_PREFIXES_EN: Tuple[str, ...] = (
        "please generate an image of", "please generate a picture of", "please create an image of",
        "generate an image of", "generate a photo of", "generate a picture of", "generate image of",
        "generate an image", "generate image", "create an image of", "create a photo of",
        "create an artwork of", "make an image of", "make a picture of", "draw a", "draw an",
        "paint a", "render a", "imagine",
    )
    CREATE_PREFIXES_FA: Tuple[str, ...] = (
        "لطفا یه تصویر از", "لطفاً یه تصویر از", "یه تصویر از", "یک تصویر از",
        "یه عکس از", "یک عکس از", "تصویری از", "عکسی از",
        "تولید تصویر از", "تولید عکس از", "یه تصویر", "یک تصویر", "یه عکس", "یک عکس",
    )
    CREATE_SUFFIXES_FA: Tuple[str, ...] = (
        "بساز", "بکش", "درست کن", "تولید کن", "ایجاد کن", "خلق کن", "طراحی کن",
    )

    UNSUPPORTED_FEATURES: Tuple[Tuple[Tuple[str, ...], str, str], ...] = (
        (
            ("export", "save as pdf", "pdf", "psd", "svg export", "print", "خروجی pdf", "فایل pdf", "خروجی بگیر", "پرینت", "چاپ"),
            "Exporting or printing directly via the Intent Assistant is not currently supported in Parto's Capability Registry. Use File -> Export.",
            "خروجی گرفتن یا چاپ مستقیم از طریق دستیار دستوری در قابلیت‌های فعلی پارتو پشتیبانی نمی‌شود. لطفاً از منوی فایل -> برون‌بری استفاده کنید.",
        ),
        (
            ("add text", "text tool", "type tool", "insert text", "font", "متن اضافه", "نوشته اضافه", "تایپ کن", "متن بذار", "فونت"),
            "Text layers and typography tools are not currently supported in Parto's Capability Registry.",
            "لایه‌های متنی و ابزار تایپوگرافی در قابلیت‌های فعلی پارتو پشتیبانی نمی‌شوند.",
        ),
        (
            ("gradient", "drop shadow", "draw circle", "draw rectangle", "vector", "magic wand", "lasso", "clone stamp", "liquify",
             "گرادیانت", "سایه بنداز", "سایه دار", "دایره بکش", "مستطیل بکش", "وکتور", "عصای جادویی", "کمند"),
            "Vector shapes, gradients, drop shadows, and advanced selection/retouch tools are not currently supported in Parto's Capability Registry.",
            "اشکال برداری، گرادیانت، سایه، و ابزارهای پیشرفته انتخاب/رتوش در قابلیت‌های فعلی پارتو پشتیبانی نمی‌شوند.",
        ),
    )

    VAGUE_COMMANDS: Tuple[str, ...] = (
        "fix it", "fix this", "do something", "change it", "edit this", "make it better", "improve it",
        "help", "what can you do",
        "درستش کن", "یه کاری بکن", "یه کاری کن", "تغییرش بده", "بهترش کن", "ویرایشش کن", "عوضش کن",
    )

    HELP_QUERIES: Tuple[str, ...] = (
        "help", "capabilities", "what can you do", "commands", "list capabilities",
        "راهنما", "چیکار میتونی بکنی", "چه کارهایی", "قابلیت ها", "دستورات",
    )

    def __init__(self) -> None:
        self.custom_synonyms: Dict[str, List[str]] = {}
        self.custom_rules: List[IntentRule] = []

    def add_synonym(self, canonical: str, alias: str) -> None:
        bucket = self.custom_synonyms.setdefault(canonical, [])
        if alias not in bucket:
            bucket.append(alias)

    def add_rule(self, rule: IntentRule) -> None:
        self.custom_rules.append(rule)

    def get_synonyms(self, canonical: str) -> Tuple[str, ...]:
        base = list(self.SYNONYM_MAP.get(canonical, ()))
        base.extend(self.custom_synonyms.get(canonical, ()))
        return tuple(base)

    def detect_aspect_ratio(self, text: str) -> Optional[Tuple[str, int, int]]:
        low = (text or "").lower()
        for key, spec in self.ASPECT_RATIO_MAP.items():
            if key in low:
                return spec
        return None

    def detect_style(self, text: str) -> Optional[str]:
        low = (text or "").lower()
        for key, style_id in self.STYLE_MAP.items():
            if key in low:
                return style_id
        return None


_DEFAULT_KB: Optional[OfflineKnowledgeBase] = None


def get_knowledge_base() -> OfflineKnowledgeBase:
    global _DEFAULT_KB
    if _DEFAULT_KB is None:
        _DEFAULT_KB = OfflineKnowledgeBase()
    return _DEFAULT_KB
