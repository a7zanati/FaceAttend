"""Minimal bilingual helper: T("عربي", "English")."""
_lang = "ar"


def set_language(lang: str) -> None:
    global _lang
    _lang = "en" if lang == "en" else "ar"


def language() -> str:
    return _lang


def T(ar: str, en: str) -> str:
    return en if _lang == "en" else ar


def is_rtl() -> bool:
    return _lang == "ar"
