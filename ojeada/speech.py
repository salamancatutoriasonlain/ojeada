"""Lectura en voz alta: speech-dispatcher (spd-say) o eSpeak NG en Linux,
«say» en macOS y la voz de Windows (System.Speech) en Windows."""

import re
import shutil
import sys

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

# PowerShell lee el texto de la entrada estándar y elige una voz en español si la hay
_PS = ("Add-Type -AssemblyName System.Speech;"
       "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
       "$v=$s.GetInstalledVoices()|Where-Object{$_.VoiceInfo.Culture.Name -like 'es*'}|Select-Object -First 1;"
       "if($v){$s.SelectVoice($v.VoiceInfo.Name)};$s.Rate=[int]$env:OJEADA_RATE;"
       "$t=[Console]::In.ReadToEnd();$s.Speak($t)")

from gi.repository import Gio, GLib


def engine():
    if IS_WINDOWS:
        return "powershell" if shutil.which("powershell") else None
    if IS_MAC and shutil.which("say"):
        return "say"
    for name in ("spd-say", "espeak-ng", "espeak"):
        if shutil.which(name):
            return name
    return None


def engine_name(eng):
    if eng is None:
        return "ninguno (instale speech-dispatcher o espeak-ng)" if not (IS_WINDOWS or IS_MAC) else "ninguno"
    return {"powershell": "voz de Windows", "say": "voz de macOS"}.get(eng, eng)


def clean(text):
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text or "")     # palabras cortadas
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


class Speaker:
    """Lee una sucesión de fragmentos; `next_chunk()` devuelve (texto, dato) o None."""

    def __init__(self, on_chunk=None, on_done=None, rate=0, language="es"):
        self.on_chunk = on_chunk
        self.on_done = on_done
        self.rate = rate          # -100..100
        self.language = language
        self.proc = None
        self.speaking = False
        self._source = None

    def start(self, next_chunk):
        self.stop()
        self.eng = engine()
        if self.eng is None:
            raise RuntimeError("No hay ningún sintetizador de voz." +
                               ("" if IS_WINDOWS or IS_MAC else " Instale speech-dispatcher o espeak-ng."))
        self._next = next_chunk
        self.speaking = True
        self._speak_next()

    def _speak_next(self):
        if not self.speaking:
            return
        item = self._next()
        while item is not None and not clean(item[0]):
            item = self._next()
        if item is None:
            self.speaking = False
            if self.on_done:
                self.on_done()
            return
        text, data = item
        if self.on_chunk:
            self.on_chunk(data)
        text = clean(text)
        wpm = int(175 + self.rate * 1.25)
        silent = Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE
        try:
            if self.eng == "powershell":
                launcher = Gio.SubprocessLauncher.new(silent | Gio.SubprocessFlags.STDIN_PIPE)
                launcher.setenv("OJEADA_RATE", str(max(-10, min(10, int(self.rate / 10)))), True)
                self.proc = launcher.spawnv(["powershell", "-NoProfile", "-NonInteractive",
                                             "-WindowStyle", "Hidden", "-Command", _PS])
                self.proc.communicate_utf8_async(text, None, self._finished_comm)
                return
            if self.eng == "say":
                args = ["say", "-r", str(max(80, wpm)), text]
            elif self.eng == "spd-say":
                args = ["spd-say", "-w", "-l", self.language, "-r", str(int(self.rate)), text]
            else:
                args = [self.eng, "-v", self.language, "-s", str(max(80, wpm)), text]
            self.proc = Gio.Subprocess.new(args, silent)
        except GLib.Error as e:
            self.speaking = False
            raise RuntimeError(e.message) from None
        self.proc.wait_async(None, self._finished)

    def _finished_comm(self, proc, res):
        try:
            proc.communicate_utf8_finish(res)
        except GLib.Error:
            pass
        self._finished(proc, None)

    def _finished(self, proc, res):
        if res is not None:
            try:
                proc.wait_finish(res)
            except GLib.Error:
                pass
        if proc is self.proc:
            self.proc = None
            if self.speaking:
                GLib.idle_add(lambda: self._speak_next() and False)

    def stop(self):
        was = self.speaking
        self.speaking = False
        if self.proc is not None:
            try:
                self.proc.force_exit()
            except Exception:
                pass
            self.proc = None
        if was and getattr(self, "eng", None) == "spd-say":
            try:
                Gio.Subprocess.new(["spd-say", "-C"], Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
            except GLib.Error:
                pass
