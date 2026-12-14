#!/usr/bin/env python3
"""Mouthpiece: local push-to-talk dictation for macOS on Apple Silicon.

Hold Right Option, speak, let go: the words are pasted at the cursor in any app.
Quick tap Right Option: hands-free mode; tap again to stop.
Everything runs on-device: Whisper large-v3-turbo through MLX. No audio leaves the Mac.
Optional "Type it in" language: the transcript is translated by local Qwen3-4B (MLX) before pasting.
Multi-out: one dictation is written once per language toggled on (a multilingual classroom), by local TranslateGemma 4B (MLX).
"""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import rumps
import sounddevice as sd
from pynput import keyboard

HOME = Path.home() / ".mouthpiece"
CONFIG = HOME / "config.json"
HISTORY = HOME / "history.jsonl"
VOCAB = HOME / "vocab.txt"
MODEL = "mlx-community/whisper-large-v3-turbo"
RATE = 16000
HOTKEY = keyboard.Key.alt_r
TAP_SECONDS = 0.35        # shorter press than this = hands-free toggle
MAX_SECONDS = 300
MIN_SECONDS = 0.3
SILENCE_RMS = 0.003
HALLUCINATIONS = {"thank you.", "thanks for watching!", "you", "thank you for watching.", "bye.", "."}
LANGS = [("Auto-detect", None), ("English", "en"), ("Korean", "ko"), ("Chinese", "zh"),
         ("Japanese", "ja"), ("French", "fr"), ("Spanish", "es"), ("Portuguese", "pt")]
# Output languages for "Type it in". None = paste what was said, untranslated.
# The code (if any) lets us skip translating when Whisper heard that language already.
OUT_LANGS = [("Same as spoken", None, None), ("English", "English", "en"),
             ("Japanese", "Japanese", "ja"), ("Chinese (simplified)", "Simplified Chinese", "zh"),
             ("Chinese (traditional)", "Traditional Chinese", None), ("Korean", "Korean", "ko"),
             ("French", "French", "fr"), ("Spanish", "Spanish", "es"), ("Portuguese", "Portuguese", "pt"),
             ("Italian", "Italian", "it"), ("German", "German", "de"), ("Russian", "Russian", "ru"),
             ("Turkish", "Turkish", "tr"), ("Thai", "Thai", "th"), ("Vietnamese", "Vietnamese", "vi")]
# Basque, Estonian and Lithuanian came out as nonsense in testing (2026-11-25); "Other…" still allows them.
TRANSLATOR = "mlx-community/Qwen3-4B-Instruct-2507-4bit"
# Multi-out: (code, menu label, label written before the line). TranslateGemma takes language codes.
MULTI_TRANSLATOR = "mlx-community/translategemma-4b-it-4bit"
MULTI_LANGS = [("en", "English", "English"), ("el", "Greek", "Ελληνικά"), ("zh-Hans", "Chinese (simplified)", "中文"),
               ("zh-TW", "Chinese (traditional)", "繁體中文"), ("ja", "Japanese", "日本語"), ("ko", "Korean", "한국어"),
               ("fr", "French", "Français"), ("es", "Spanish", "Español"), ("pt", "Portuguese", "Português"),
               ("it", "Italian", "Italiano"), ("de", "German", "Deutsch"), ("ru", "Russian", "Русский"),
               ("tr", "Turkish", "Türkçe"), ("th", "Thai", "ไทย"), ("vi", "Vietnamese", "Tiếng Việt"),
               ("ar", "Arabic", "العربية")]
MULTI_DEFAULT = ["en", "el", "zh-Hans", "ja", "ko", "fr", "es"]
MULTI_KEY = "M"  # Control + left Option + M turns multi-out on and off
# Control + left Option + a key picks the output language. 0 = Same as spoken.
# Override in config.json ("shortcuts": {"E": "English", ...}); a letter or digit, any language name.
DEFAULT_SHORTCUTS = {"0": None, "E": "English", "J": "Japanese", "K": "Korean", "S": "Spanish",
                     "C": "Simplified Chinese", "I": "Italian"}
KEY_VK = {0: "A", 11: "B", 8: "C", 2: "D", 14: "E", 3: "F", 5: "G", 4: "H", 34: "I", 38: "J", 40: "K", 37: "L",
          46: "M", 45: "N", 31: "O", 35: "P", 12: "Q", 15: "R", 1: "S", 17: "T", 32: "U", 9: "V", 13: "W", 7: "X",
          16: "Y", 6: "Z", 29: "0", 18: "1", 19: "2", 20: "3", 21: "4", 23: "5", 22: "6", 26: "7", 28: "8",
          25: "9"}  # Mac key codes, so the layout and Option-characters don't matter
CTRL_KEYS = {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}
LEFT_ALT = {keyboard.Key.alt, keyboard.Key.alt_l}
# Short tag shown next to the mic in the menu bar while a "Type it in" language is on.
BADGE = {"English": "EN", "Japanese": "日", "Simplified Chinese": "中", "Traditional Chinese": "繁", "Korean": "한",
         "French": "FR", "Spanish": "ES", "Portuguese": "PT", "Italian": "IT", "German": "DE", "Russian": "RU",
         "Turkish": "TR", "Thai": "ไท", "Vietnamese": "VI"}
DEFAULTS = {"language": "en", "output": None, "sounds": True,
            "multi": False, "multi_langs": MULTI_DEFAULT, "multi_labels": True}
ENV = {**os.environ, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}  # pbcopy needs this for 한글/中文

ICON = {"loading": "⏳", "idle": "🎙", "rec": "🔴", "work": "✍️"}


def load_config():
    try:
        return {**DEFAULTS, **json.loads(CONFIG.read_text())}
    except Exception:
        return dict(DEFAULTS)


def sound(name):
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{name}.aiff"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Mouthpiece(rumps.App):
    def __init__(self):
        super().__init__("Mouthpiece", title=ICON["loading"], quit_button=None)
        HOME.mkdir(exist_ok=True)
        self.cfg = load_config()
        self.state = "loading"
        self.frames = []
        self.stream = None
        self.press_at = 0.0
        self.handsfree = False
        self.ignore_release = False
        self.last_text = ""
        self.lock = threading.Lock()
        self.llm = None
        self.tg = None  # TranslateGemma, for multi-out
        self.tg_lock = threading.Lock()
        self.pending_multi = False
        self.progress = ""
        self.mods = set()
        self.pending_output = ()  # set by the key listener, applied on the main thread
        self.llm_lock = threading.Lock()
        self.kb = keyboard.Controller()

        self.lang_items = {}
        lang_menu = rumps.MenuItem("I'm speaking")
        for label, code in LANGS:
            item = rumps.MenuItem(label, callback=self.pick_lang)
            item.state = int(code == self.cfg["language"])
            self.lang_items[label] = (item, code)
            lang_menu.add(item)
        self.out_items = {}
        out_menu = rumps.MenuItem("Type it in")
        self.shortcuts = {k.upper(): v for k, v in self.cfg.get("shortcuts", DEFAULT_SHORTCUTS).items()}
        keys = {name: k for k, name in self.shortcuts.items()}
        for label, name, code in OUT_LANGS:
            hint = f"    ⌃⌥{keys[name]}" if name in keys else ""
            item = rumps.MenuItem(label + hint, callback=self.pick_output)
            self.out_items[label] = (item, name)
            out_menu.add(item)
        out_menu.add(None)
        self.other_item = rumps.MenuItem("Other…", callback=self.pick_other)
        out_menu.add(self.other_item)
        self.mark_output()
        multi_menu = rumps.MenuItem("Multi-out")
        self.multi_item = rumps.MenuItem(f"Multi-out on    ⌃⌥{MULTI_KEY}", callback=lambda _: self.toggle_multi())
        self.multi_item.state = int(self.cfg["multi"])
        multi_menu.add(self.multi_item)
        multi_menu.add(None)
        self.multi_lang_items = {}
        for code, label, _ in MULTI_LANGS:
            item = rumps.MenuItem(label, callback=self.pick_multi_lang)
            item.state = int(code in self.cfg["multi_langs"])
            self.multi_lang_items[code] = item
            multi_menu.add(item)
        multi_menu.add(None)
        self.multi_label_item = rumps.MenuItem("Write the language name first", callback=self.toggle_multi_labels)
        self.multi_label_item.state = int(self.cfg["multi_labels"])
        multi_menu.add(self.multi_label_item)
        self.sound_item = rumps.MenuItem("Sounds", callback=self.toggle_sounds)
        self.sound_item.state = int(self.cfg["sounds"])
        self.menu = [
            rumps.MenuItem("Hold Right Option to talk · tap for hands-free"),
            rumps.MenuItem("Control + left Option + E J K S C I: output language · 0 off"),
            rumps.MenuItem(f"Control + left Option + {MULTI_KEY}: multi-out on or off"),
            None,
            lang_menu,
            out_menu,
            multi_menu,
            self.sound_item,
            rumps.MenuItem("Paste last again", callback=lambda _: self.paste(self.last_text)),
            rumps.MenuItem("Edit vocabulary…", callback=lambda _: subprocess.run(["open", "-t", str(VOCAB)])),
            rumps.MenuItem("Open history", callback=lambda _: subprocess.run(["open", "-t", str(HISTORY)])),
            None,
            rumps.MenuItem("Quit Mouthpiece", callback=lambda _: rumps.quit_application()),
        ]
        VOCAB.touch(exist_ok=True)
        HISTORY.touch(exist_ok=True)

        rumps.Timer(self.refresh_icon, 0.1).start()
        threading.Thread(target=self.warm_up, daemon=True).start()
        keyboard.Listener(on_press=self.on_press, on_release=self.on_release, daemon=True).start()

    # ---------- menu ----------
    def save(self):
        CONFIG.write_text(json.dumps(self.cfg, indent=2))

    def pick_lang(self, sender):
        for label, (item, code) in self.lang_items.items():
            item.state = int(item is sender)
            if item is sender:
                self.cfg["language"] = code
        self.save()

    def mark_output(self):
        want = self.cfg["output"]
        known = False
        for label, (item, name) in self.out_items.items():
            item.state = int(name == want)
            known = known or name == want
        self.other_item.state = int(not known)
        self.other_item.title = f"Other… ({want})" if not known else "Other…"

    def set_output(self, name):
        self.cfg["output"] = name
        self.mark_output()
        self.save()
        if name:  # load Qwen now so the first dictation is not slow
            threading.Thread(target=self.load_translator, daemon=True).start()

    def pick_output(self, sender):
        for label, (item, name) in self.out_items.items():
            if item is sender:
                self.set_output(name)

    def pick_other(self, _):
        w = rumps.Window("Type the language Mouthpiece should write in (for example Vietnamese, Hindi, Latin).",
                         "Type it in", default_text=self.cfg["output"] or "", ok="Use it", cancel="Cancel",
                         dimensions=(260, 24))
        r = w.run()
        name = " ".join(r.text.split())
        if r.clicked and name:
            self.set_output(name[:40])

    def toggle_multi(self):
        self.cfg["multi"] = not self.cfg["multi"]
        self.multi_item.state = int(self.cfg["multi"])
        self.save()
        if self.cfg["multi"]:
            threading.Thread(target=self.load_multi, daemon=True).start()

    def pick_multi_lang(self, sender):
        for code, item in self.multi_lang_items.items():
            if item is sender:
                item.state = int(not item.state)
        # keep the menu's order, so the lines always come out in the same order
        self.cfg["multi_langs"] = [c for c, _, _ in MULTI_LANGS if self.multi_lang_items[c].state]
        self.save()

    def toggle_multi_labels(self, sender):
        sender.state = int(not sender.state)
        self.cfg["multi_labels"] = bool(sender.state)
        self.save()

    def toggle_sounds(self, sender):
        sender.state = int(not sender.state)
        self.cfg["sounds"] = bool(sender.state)
        self.save()

    def refresh_icon(self, _):
        if self.pending_output:  # a shortcut was pressed; menus may only change on this thread
            (name,), self.pending_output = self.pending_output, ()
            if name != self.cfg["output"]:
                self.set_output(name)
            if self.cfg["sounds"]:
                sound("Purr" if name else "Bottle")
        if self.pending_multi:
            self.pending_multi = False
            self.toggle_multi()
            if self.cfg["sounds"]:
                sound("Purr" if self.cfg["multi"] else "Bottle")
        out = self.cfg["output"]
        if self.cfg["multi"]:
            title = ICON[self.state] + f" ×{len(self.cfg['multi_langs'])}" + self.progress
        else:
            title = ICON[self.state] + (f" {BADGE.get(out, out[:2].upper())}" if out else "")
        if self.title != title:
            self.title = title

    # ---------- model ----------
    def warm_up(self):
        import mlx_whisper  # slow import, keep it off the main thread
        self.whisper = mlx_whisper
        mlx_whisper.transcribe(np.zeros(RATE, dtype=np.float32), path_or_hf_repo=MODEL,
                               language="en", verbose=None)
        if self.cfg.get("output"):
            self.load_translator()
        if self.cfg.get("multi"):
            self.load_multi()
        self.state = "idle"
        print("ready", flush=True)

    # ---------- translation (local Qwen3-4B via MLX, about 1 s a sentence on the M2) ----------
    def load_translator(self):
        with self.llm_lock:
            if self.llm is None:
                from mlx_lm import load
                self.llm = load(TRANSLATOR)
                print("translator ready", flush=True)
        return self.llm

    def translate(self, text, target):
        from mlx_lm import generate
        model, tok = self.load_translator()
        prompt = (f"Translate the user's dictated text into {target}. It was spoken aloud, so keep the "
                  f"speaker's meaning, tone and first person. Keep names as they are. If it is already in "
                  f"{target}, return it unchanged. Output only the {target} text: no quotes, notes or romanization.")
        chat = tok.apply_chat_template([{"role": "system", "content": prompt}, {"role": "user", "content": text}],
                                       add_generation_prompt=True, tokenize=False)
        with self.llm_lock:
            out = generate(model, tok, prompt=chat, max_tokens=max(200, len(text) * 3), verbose=False).strip()
        pairs = {'"': '"', "'": "'", "“": "”", "「": "」", "『": "』"}
        if len(out) > 1 and pairs.get(out[0]) == out[-1]:
            out = out[1:-1].strip()
        return " ".join(out.split())

    # ---------- multi-out (local TranslateGemma 4B via MLX, about 2 s a language on the M2) ----------
    def load_multi(self):
        with self.tg_lock:
            if self.tg is None:
                from mlx_lm import load
                model, tok = load(MULTI_TRANSLATOR)
                tok.add_eos_token("<end_of_turn>")  # the converted model doesn't stop on its own
                self.tg = (model, tok)
                print("multi-out translator ready", flush=True)
        return self.tg

    def translate_to(self, text, source, target):
        from mlx_lm import generate
        model, tok = self.load_multi()
        msgs = [{"role": "user", "content": [{"type": "text", "source_lang_code": source,
                                              "target_lang_code": target, "text": text}]}]
        chat = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
        with self.tg_lock:
            out = generate(model, tok, prompt=chat, max_tokens=max(200, len(text) * 4), verbose=False)
        return " ".join(out.split("<end_of_turn>")[0].split())

    def multi_out(self, said, heard):
        """Paste one line per language as each one is ready. Returns {code: text}."""
        langs = list(self.cfg["multi_langs"])
        names = {c: n for c, _, n in MULTI_LANGS}
        source = heard or "en"
        results, saved, pasted = {}, None, False
        for i, code in enumerate(langs):
            self.progress = f" {i + 1}/{len(langs)}"
            if code.split("-")[0] == source and code != "zh-TW":
                line = said
            else:
                try:
                    line = self.translate_to(said, source, code) or "…"
                except Exception as e:
                    print(f"multi-out {code} error:", e, flush=True)
                    line = "(couldn't translate)"
            results[code] = line
            label = f"{names[code]}: " if self.cfg["multi_labels"] else ""
            saved = self.paste(label + line + "\n", restore=False, keep=saved)
            pasted = True
        if pasted:  # one blank line between dictations, then the old clipboard comes back
            self.paste("\n", restore=True, keep=saved)
        self.progress = ""
        return results

    # ---------- hotkey ----------
    def on_press(self, key):
        if key in CTRL_KEYS:
            self.mods.add("ctrl")
        elif key in LEFT_ALT:
            self.mods.add("alt")
        elif self.mods >= {"ctrl", "alt"} and KEY_VK.get(getattr(key, "vk", None)) == MULTI_KEY:
            self.pending_multi = True
            return
        elif self.mods >= {"ctrl", "alt"} and KEY_VK.get(getattr(key, "vk", None)) in self.shortcuts:
            self.pending_output = (self.shortcuts[KEY_VK[key.vk]],)
            return
        if key != HOTKEY or self.state == "loading" or "ctrl" in self.mods:
            return
        with self.lock:
            if self.state == "rec" and self.handsfree:
                self.ignore_release = True
                self.stop()
            elif self.state == "idle" and self.press_at == 0.0:
                self.press_at = time.time()
                self.handsfree = False
                self.start()

    def on_release(self, key):
        if key in CTRL_KEYS:
            self.mods.discard("ctrl")
        elif key in LEFT_ALT:
            self.mods.discard("alt")
        if key != HOTKEY:
            return
        with self.lock:
            if self.ignore_release:
                self.ignore_release = False
                return
            held = time.time() - self.press_at if self.press_at else 0
            self.press_at = 0.0
            if self.state != "rec":
                return
            if held < TAP_SECONDS:
                self.handsfree = True
                if self.cfg["sounds"]:
                    sound("Morse")
            else:
                self.stop()

    # ---------- audio ----------
    def start(self):
        self.frames = []
        def cb(indata, n, t, status):
            self.frames.append(indata[:, 0].copy())
            if len(self.frames) * n > MAX_SECONDS * RATE:
                threading.Thread(target=lambda: (self.lock.acquire(), self.stop(), self.lock.release())).start()
        try:
            self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=cb)
            self.stream.start()
        except Exception as e:
            print("mic error:", e, flush=True)
            rumps.notification("Mouthpiece", "Can't open the microphone",
                               "System Settings > Privacy & Security > Microphone: turn on Python.")
            self.press_at = 0.0
            return
        self.state = "rec"
        if self.cfg["sounds"]:
            sound("Tink")

    def stop(self):
        if self.state != "rec":
            return
        self.stream.stop()
        self.stream.close()
        self.stream = None
        self.handsfree = False
        self.press_at = 0.0
        self.state = "work"
        if self.cfg["sounds"]:
            sound("Pop")
        audio = np.concatenate(self.frames) if self.frames else np.zeros(0, np.float32)
        threading.Thread(target=self.transcribe, args=(audio,), daemon=True).start()

    def transcribe(self, audio):
        try:
            secs = len(audio) / RATE
            rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
            print(f"clip {secs:.1f}s rms {rms:.4f}", flush=True)
            if secs < MIN_SECONDS or rms < SILENCE_RMS:
                if secs >= MIN_SECONDS and rms == 0.0:
                    rumps.notification("Mouthpiece", "The mic is giving silence",
                                       "System Settings > Privacy & Security > Microphone: turn on Mouthpiece.")
                return
            lang = self.cfg["language"]
            vocab = ", ".join(w.strip() for w in VOCAB.read_text().splitlines() if w.strip())
            t0 = time.time()
            out = self.whisper.transcribe(
                audio, path_or_hf_repo=MODEL, language=lang, verbose=None,
                initial_prompt=(f"Vocabulary: {vocab}." if vocab and lang in ("en", None) else None),
                condition_on_previous_text=False,
            )
            text = " ".join(out.get("text", "").split())
            if not text or text.lower() in HALLUCINATIONS:
                return
            heard = out.get("language")
            if self.cfg.get("multi") and self.cfg.get("multi_langs"):
                lines = self.multi_out(text, heard)
                self.last_text = "\n".join(lines.values())
                entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(secs, 1),
                         "took": round(time.time() - t0, 2), "lang": heard, "said": text, "multi": lines}
                with HISTORY.open("a") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                return
            said, target = text, self.cfg.get("output")
            codes = {name: code for _, name, code in OUT_LANGS}
            if target and not (codes.get(target) and codes.get(target) == heard):
                try:
                    text = self.translate(said, target) or said
                except Exception as e:
                    print("translate error:", e, flush=True)
                    rumps.notification("Mouthpiece", "Couldn't translate, pasted what you said",
                                       "Details in ~/Library/Logs/mouthpiece.log")
                    target = None
            else:
                target = None
            self.last_text = text
            self.paste(text + " ")
            entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(secs, 1),
                     "took": round(time.time() - t0, 2), "lang": heard, "text": text}
            if target:
                entry.update(translated_to=target, said=said)
            with HISTORY.open("a") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            print("transcribe error:", e, flush=True)
        finally:
            self.state = "idle"

    # ---------- output ----------
    def paste(self, text, restore=True, keep=None):
        """Paste via the clipboard. keep = clipboard saved by an earlier paste in the same run.
        restore=False leaves our text on the clipboard and returns what to put back later."""
        if not text:
            return keep
        old = keep if keep is not None else subprocess.run(["pbpaste"], capture_output=True, env=ENV).stdout
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), env=ENV)
        time.sleep(0.05)
        with self.kb.pressed(keyboard.Key.cmd):
            self.kb.press("v")
            self.kb.release("v")
        time.sleep(0.3)
        if not restore:
            return old
        if old:  # put back whatever text was on the clipboard before
            subprocess.run(["pbcopy"], input=old, env=ENV)


if __name__ == "__main__":
    Mouthpiece().run()
