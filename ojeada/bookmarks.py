"""Marcadores (como el menú Marcadores de Skim): accesos a una página de un
documento concreto, guardados en ~/.config/ojeada/marcadores.json."""

import json
import os

from gi.repository import GLib

PATH = os.path.join(GLib.get_user_config_dir(), "ojeada", "marcadores.json")


class Bookmarks:
    def __init__(self):
        self.items = []          # [{"label", "path", "page"}]
        self.listeners = []
        self.load()

    def load(self):
        try:
            with open(PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            self.items = [d for d in data if isinstance(d, dict) and "path" in d]
        except (OSError, ValueError):
            self.items = []

    def save(self):
        try:
            os.makedirs(os.path.dirname(PATH), exist_ok=True)
            tmp = PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.items, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, PATH)
        except OSError:
            pass
        for cb in list(self.listeners):
            cb()

    def add(self, label, path, page):
        self.items.append({"label": label, "path": path, "page": int(page)})
        self.save()

    def remove(self, index):
        if 0 <= index < len(self.items):
            del self.items[index]
            self.save()

    def rename(self, index, label):
        if 0 <= index < len(self.items):
            self.items[index]["label"] = label
            self.save()

    def move(self, index, delta):
        j = index + delta
        if 0 <= index < len(self.items) and 0 <= j < len(self.items):
            self.items[index], self.items[j] = self.items[j], self.items[index]
            self.save()


bookmarks = Bookmarks()
