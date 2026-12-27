# -*- coding: utf-8 -*-
"""Externalized JSON localization loader.

Drop any `<lang_code>.json` into `locales/` with a `_meta.name` field and it
automatically becomes available in the UI without modifying Python code.
"""

from __future__ import annotations

import json
import os
from typing import Any

from core.paths import LOCALES_DIR

_CACHE: dict[str, dict[str, Any]] = {}
_LANGUAGES: dict[str, str] = {}


def reload_locales(locales_dir: str | None = None) -> dict[str, str]:
    """Scan locales/*.json and load all language packs into memory."""
    global _CACHE, _LANGUAGES
    _CACHE = {}
    _LANGUAGES = {}
    directory = locales_dir or LOCALES_DIR
    if not os.path.isdir(directory):
        return _LANGUAGES
    for fname in sorted(os.listdir(directory)):
        if not fname.lower().endswith(".json"):
            continue
        code = os.path.splitext(fname)[0]
        fpath = os.path.join(directory, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _CACHE[code] = data
                meta = data.get("_meta") or {}
                _LANGUAGES[code] = str(meta.get("name") or code)
        except Exception:
            continue
    return _LANGUAGES


def available_languages() -> dict[str, str]:
    if not _LANGUAGES:
        reload_locales()
    return dict(_LANGUAGES)


def _get_pack(lang: str) -> dict[str, Any]:
    if not _CACHE:
        reload_locales()
    return _CACHE.get(lang) or _CACHE.get("zh_TW") or _CACHE.get("en") or {}


def tr(cfg: dict | None, key: str, *args: Any) -> str:
    """Translate `key` according to `cfg['language']`, formatting with `*args`."""
    lang = (cfg or {}).get("language", "zh_TW")
    pack = _get_pack(lang)
    val = pack.get(key)
    if val is None:
        val = _get_pack("zh_TW").get(key) or _get_pack("en").get(key) or key
    if not isinstance(val, str):
        return str(val)
    if args:
        try:
            return val % args
        except Exception:
            return val
    return val


def labels_for(cfg: dict | None, mode: str) -> dict[str, str]:
    """Return behavior alert label mapping for 'exam' or 'class' mode."""
    lang = (cfg or {}).get("language", "zh_TW")
    pack = _get_pack(lang)
    section = "labels_exam" if mode == "exam" else "labels_class"
    labels = pack.get(section)
    if isinstance(labels, dict):
        return dict(labels)
    fallback = _get_pack("zh_TW").get(section) or {}
    return dict(fallback)
