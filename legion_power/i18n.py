"""Language selection for the unprivileged application and CLI."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

from .translations import EN

OPTIONS = ("auto", "ru", "en")


def system_language() -> str:
    names = os.environ.get("LANGUAGE", "").split(":")
    names.append(os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG", ""))
    for name in names:
        code = name.lower().split(".")[0].split("@")[0].replace("-", "_").split("_")[0]
        if code in ("ru", "en"):
            return code
    return "en"


def _file() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "legion-power" / "language"


def _initial() -> str:
    override = os.environ.get("LEGION_POWER_LANG")
    if override in OPTIONS:
        return override
    if os.geteuid() != 0:
        try:
            with _file().open("r", encoding="ascii") as stream:
                value = stream.read(16).strip()
            if value in OPTIONS:
                return value
        except (OSError, UnicodeError, RuntimeError):
            pass
    return "auto"


preference = _initial()
language = system_language() if preference == "auto" else preference


def select(preferred: str, *, save=False):
    """Only explicit changes in the window persist, independently of presets."""
    global preference, language
    if preferred not in OPTIONS:
        raise ValueError(preferred)
    if save:
        path = _file()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="ascii", delete=False) as out:
            try:
                out.write(preferred + "\n")
                out.close()
                os.replace(out.name, path)
            finally:
                Path(out.name).unlink(missing_ok=True)
    preference = preferred
    language = system_language() if preference == "auto" else preference


def tr(text: str) -> str:
    """Russian is the source language. Technical strings pass through unchanged."""
    return EN.get(text, text) if language == "en" else text
