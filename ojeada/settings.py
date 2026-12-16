"""Preferencias y memoria por documento (página, zoom y modo de cada PDF),
como hace Skim. Se guardan en ~/.config/ojeada/."""

import json
import os
import sys

from gi.repository import GLib

DIR = os.path.join(GLib.get_user_config_dir(), "ojeada")
SETTINGS = os.path.join(DIR, "preferencias.json")
HISTORY = os.path.join(DIR, "documentos.json")
MAX_HISTORY = 300

DEFAULTS = {
    "window_width": 1240,
    "window_height": 820,
    "maximized": False,
    "left_pane": True,
    "right_pane": True,
    "left_width": 190,
    "right_width": 250,
    "toolbar": True,
    "statusbar": True,
    "display_mode": 1,
    "book_mode": False,
    "page_breaks": True,
    "auto_scale": True,
    "remember_page": True,
    "remember_snapshots": True,
    "fit_page": False,
    "catalog_thumb": 160,
    "latex_editor": ("xed +%line %file" if sys.platform.startswith("linux") else
                     "texworks --position=%line %file" if sys.platform.startswith("win") else
                     "open -a TeXShop %file"),
    "transition": "fade",
    "transition_duration": 0.6,
    "speech_rate": 0,
    "pdf_text_font": "Helvetica",
}


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, type(default)):
            return data
    except (OSError, ValueError):
        pass
    return default


def _save(path, data):
    try:
        os.makedirs(DIR, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError:
        pass


class Settings:
    def __init__(self):
        self.data = dict(DEFAULTS)
        self.data.update(_load(SETTINGS, {}))
        self.history = _load(HISTORY, {})

    def __getitem__(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v

    def save(self):
        _save(SETTINGS, self.data)

    def doc_state(self, path):
        return self.history.get(path)

    def set_doc_state(self, path, state):
        self.history.pop(path, None)
        self.history[path] = state
        while len(self.history) > MAX_HISTORY:
            self.history.pop(next(iter(self.history)))
        _save(HISTORY, self.history)


settings = Settings()
