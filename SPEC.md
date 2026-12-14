# Mouthpiece: Build Specification

Local push-to-talk dictation and translation for macOS
Version 1.0 spec, written 2026-12-04 from a working build (in daily use since 2026-11-25)
Author: Kramer Gibson

---

## 0. Note to the AI assistant reading this

This document is a complete specification for building Mouthpiece on a new Mac. Build it as described, in the order of Section 13 (Build plan), and check it against Section 14 (Acceptance tests) before calling it done. Where this spec gives an exact value (a model name, a key code, a timing), use it: each one was chosen after testing. Where it says "your choice", pick something sensible and tell the user what you picked.

Replace every `com.example.mouthpiece` with an identifier of the user's choosing (for example `com.<theirname>.mouthpiece`). Use it consistently in the app bundle, the code signature and the launchd label.

Assume the user may be new to coding. Any command they must type themselves should be one short line, or a script you save for them that they run with one short line. The install script must be safe to run twice and must print a plain check at the end.

A working reference build (mouthpiece.py and install.sh) sits beside this spec in the repository.

---

## 1. What it is

Mouthpiece is a menu bar app. The user holds the Right Option key, speaks, and lets go. A second later the words are typed at the cursor in whatever app is in front: email, a document, a chat window, a browser.

It can also translate. If the user picks an output language, Mouthpiece translates what was said before typing it. A third mode, multi-out, writes one dictation in several languages at once, one line per language, for a multilingual classroom.

Everything runs on the Mac. No audio or text goes to the internet, there is no account, and there is no per-word cost. After the models are downloaded once, it works with Wi-Fi off.

Done when: the user holds Right Option, speaks a sentence in English or Spanish, lets go, and the text appears at the cursor in any app; and with an output language set, the translated text appears instead.

---

## 2. Requirements

- A Mac with Apple Silicon (M1 or later). The models run through Apple's MLX framework, which does not run on Intel Macs.
- macOS 14 or later.
- 16 GB of memory recommended. 8 GB works for dictation alone; translation models add 2 to 2.5 GB each while loaded.
- About 7 GB of free disk for the three models.
- Python 3.12 or 3.13 from python.org (see Section 10 for why this choice matters).
- Internet once, for the install. Never again after that.

---

## 3. How it works (the pipeline)

```
Hold Right Option
      |
      v
Microphone -> 16 kHz mono audio, kept in memory
      |
Release Right Option
      |
      v
Silence check (too short or too quiet = discard)
      |
      v
Whisper large-v3-turbo (speech to text, on-device via MLX)
      |
      v
Hallucination filter (drop "Thank you." and similar)
      |
      +--> Output language = "Same as spoken" --> paste the text
      |
      +--> Output language = a language --> Qwen3-4B translates --> paste
      |
      +--> Multi-out on --> TranslateGemma 4B, once per language --> paste each line
      |
      v
Append a record to history.jsonl
```

Pasting works through the clipboard: save the current clipboard, put the new text on it, press Cmd+V for the user, then put the old clipboard back. That is why it works in every app.

---

## 4. Models

All three come from the `mlx-community` organization on Hugging Face, already converted to MLX format. Download them once at install; at runtime set `HF_HUB_OFFLINE=1` so nothing reaches the network.

| Job | Model | Size | Speed on an M2 | When loaded |
|---|---|---|---|---|
| Speech to text | `mlx-community/whisper-large-v3-turbo` | about 1.6 GB | about 1 s for a 5 s clip | Always, at startup |
| Translate (single language) | `mlx-community/Qwen3-4B-Instruct-2507-4bit` | about 2.3 GB | about 1 s a sentence | Only when an output language is set |
| Translate (multi-out) | `mlx-community/translategemma-4b-it-4bit` | about 2.1 GB | about 2 s a language | Only while multi-out is on |

Why these:
- Whisper large-v3-turbo is the best accuracy-to-speed trade for local dictation. Run it with the `mlx-whisper` package.
- Qwen3-4B-Instruct was tested against other local models. It handles English, Spanish, French, Portuguese, Italian, German, Japanese, Chinese and Korean well. It produced nonsense for Basque, Estonian and Lithuanian, so those are left off the menu. Larger general models through Ollama were either slow (over a minute) or mixed English into Japanese and Korean, so do not use Ollama.
- TranslateGemma 4B is Google's translation-tuned Gemma. On classroom sentences it beat Qwen3-4B (it used the correct plural "you" for a class in Spanish and French, and got Greek vocabulary right where Qwen did not). It still makes occasional mistakes: good enough to help listeners follow, not for anything printed.

Whisper's own limits, learned in testing:
- Whisper picks one language per clip. Auto-detect lets it guess.
- Setting the spoken language to English while speaking another language makes Whisper output rough English (its built-in translation only goes into English).
- Setting the spoken language to, say, Japanese while speaking English does nothing useful. That is why translation is a separate step with its own model.

---

## 5. Controls

### 5.1 The talk key: Right Option

- Hold and release (press longer than 0.35 s): records while held, transcribes on release.
- Quick tap (shorter than 0.35 s): hands-free mode. Recording continues after release. Tap Right Option again to stop and transcribe. Play a short sound when hands-free starts.
- If Control is held, Right Option never starts a recording (so the shortcuts below cannot trigger it by accident).
- Ignore the key entirely while models are still loading.

### 5.2 Language shortcuts: Control + left Option + a key

| Keys | Effect |
|---|---|
| Control + left Option + E | Output in English |
| Control + left Option + S | Output in Spanish |
| Control + left Option + J | Output in Japanese |
| Control + left Option + K | Output in Korean |
| Control + left Option + C | Output in Chinese (simplified) |
| Control + left Option + I | Output in Italian |
| Control + left Option + 0 | Back to "Same as spoken" (no translation) |
| Control + left Option + M | Multi-out on or off |

Implementation details that matter:
- Match keys by macOS virtual key code, not by character. With Option held, macOS turns letters into special characters (Option+E is a dead key), and non-US layouts move letters. The key codes are:
  A 0, B 11, C 8, D 2, E 14, F 3, G 5, H 4, I 34, J 38, K 40, L 37, M 46, N 45, O 31, P 35, Q 12, R 15, S 1, T 17, U 32, V 9, W 13, X 7, Y 16, Z 6, 0 29, 1 18, 2 19, 3 20, 4 21, 5 23, 6 22, 7 26, 8 28, 9 25.
- Track Control and left Option as held modifiers (press adds, release removes). Treat `Key.alt` and `Key.alt_l` both as left Option.
- The keyboard listener runs on a background thread. Menu changes must happen on the main thread: the listener sets a pending flag, and a 0.1 s timer on the main thread applies it.
- Confirm a shortcut with a sound: "Purr" when a language turns on, "Bottle" when going back to "Same as spoken" or turning multi-out off.
- The shortcut map is user-editable in config (Section 8). A custom map replaces the default set completely.

---

## 6. Menu bar

### 6.1 Icon (the menu bar title)

| State | Title |
|---|---|
| Loading models | ⏳ |
| Ready | 🎙 |
| Recording | 🔴 |
| Transcribing or translating | ✍️ |

When an output language is set, add a short tag after the icon: 🎙 ES, 🎙 日, 🎙 中, 🎙 한, 🎙 EN, 🎙 FR, and so on. For a language typed in by hand, use its first two letters in capitals.

When multi-out is on, show the language count instead (🎙 ×7), and while working show progress (✍️ ×7 3/7).

### 6.2 Menu items, top to bottom

1. A disabled hint line: "Hold Right Option to talk · tap for hands-free"
2. A disabled hint line listing the language shortcuts
3. A disabled hint line for the multi-out shortcut
4. Separator
5. I'm speaking (submenu, one checked): English (default), Auto-detect, Korean, Chinese, Japanese, French, Spanish, Portuguese. Sets the language passed to Whisper. Auto-detect passes none.
6. Type it in (submenu, one checked): Same as spoken (default), English, Japanese, Chinese (simplified), Chinese (traditional), Korean, French, Spanish, Portuguese, Italian, German, Russian, Turkish, Thai, Vietnamese; separator; "Other…". Items with a shortcut show it after the name (for example "Spanish    ⌃⌥S"). "Other…" opens a text box where the user types any language name (40 characters max); when one is in use, the item reads "Other… (Hindi)" and is checked.
7. Multi-out (submenu): "Multi-out on    ⌃⌥M" (checkbox); separator; one checkbox per language (Section 7.3); separator; "Write the language name first" (checkbox, default on).
8. Sounds (checkbox, default on)
9. Paste last again
10. Edit vocabulary… (opens vocab.txt in the default text editor)
11. Open history (opens history.jsonl in the default text editor)
12. Separator
13. Quit Mouthpiece

Every menu change saves the config file immediately.

Note for a user who mostly speaks another language: consider making that language the default for "I'm speaking", or Auto-detect if they switch between languages often. Your choice; ask the user.

---

## 7. Behaviour in detail

### 7.1 Recording

- Sample rate 16,000 Hz, mono, float32 (Whisper's native format). Use the `sounddevice` package with an input stream callback that appends each block to a list.
- Maximum recording 300 s; at that point stop automatically and transcribe.
- Sounds (macOS system sounds in `/System/Library/Sounds/`, played with `afplay` so nothing blocks): "Tink" on start, "Pop" on stop, "Morse" when hands-free starts.
- If the microphone cannot open, show a notification pointing to System Settings > Privacy & Security > Microphone, and return to ready.

### 7.2 Transcribing

1. Join the audio blocks. Compute length in seconds and RMS loudness. Log one line: `clip 4.2s rms 0.0213`.
2. Discard if shorter than 0.3 s or RMS below 0.003. If the clip is long enough but RMS is exactly 0.0, the mic is being blocked by macOS: show a notification saying so (see Section 10).
3. Run Whisper with:
   - `language` = the "I'm speaking" setting (None for Auto-detect)
   - `condition_on_previous_text=False` (stops runaway repetition)
   - `initial_prompt` = `"Vocabulary: name1, name2, ..."` from vocab.txt, only when the language is English or Auto-detect (it hurts other languages)
4. Collapse whitespace. If the result is empty, or matches (case-insensitive) one of Whisper's known silence hallucinations: "thank you.", "thanks for watching!", "you", "thank you for watching.", "bye.", ".", discard it.
5. Keep the language Whisper reports hearing (`out["language"]`); translation uses it.

Warm-up: at startup, on a background thread, import mlx_whisper and transcribe one second of silence. This loads the model so the first real dictation is fast. Load the translator too if an output language is already set, and the multi-out model if multi-out is on. Then switch the icon to ready.

### 7.3 Translation, single language ("Type it in")

- Skip translation when Whisper heard the target language already (for example, output Spanish and the user spoke Spanish). Each menu language has a Whisper code for this check: English en, Japanese ja, Chinese (simplified) zh, Korean ko, French fr, Spanish es, Portuguese pt, Italian it, German de, Russian ru, Turkish tr, Thai th, Vietnamese vi. Chinese (traditional) and "Other…" languages have no code, so they always translate.
- Load Qwen with `mlx_lm.load()` the moment an output language is picked (on a background thread), so the first dictation is not slow. Keep it in memory.
- System prompt, word for word, with `{target}` as the language name ("Spanish", "Simplified Chinese"):

  > Translate the user's dictated text into {target}. It was spoken aloud, so keep the speaker's meaning, tone and first person. Keep names as they are. If it is already in {target}, return it unchanged. Output only the {target} text: no quotes, notes or romanization.

- The transcript goes in as the user message. Build the prompt with the tokenizer's chat template (`add_generation_prompt=True`).
- `max_tokens` = the larger of 200 and three times the character count of the input.
- Clean the output: trim; if wrapped in a matching pair of quotes (" ", ' ', “ ”, 「 」, 『 』), remove them; collapse whitespace.
- If translation fails for any reason, paste what was said and show a notification: "Couldn't translate, pasted what you said".
- Guard the model with a lock; only one generation at a time.

### 7.4 Multi-out (several languages at once)

For a room where listeners speak different languages: the teacher says one sentence, and it appears once per ticked language.

- Languages offered, with the language code TranslateGemma takes and the label written before the line:

| Menu name | Code | Line label |
|---|---|---|
| English | en | English |
| Greek | el | Ελληνικά |
| Chinese (simplified) | zh-Hans | 中文 |
| Chinese (traditional) | zh-TW | 繁體中文 |
| Japanese | ja | 日本語 |
| Korean | ko | 한국어 |
| French | fr | Français |
| Spanish | es | Español |
| Portuguese | pt | Português |
| Italian | it | Italiano |
| German | de | Deutsch |
| Russian | ru | Русский |
| Turkish | tr | Türkçe |
| Thai | th | ไทย |
| Vietnamese | vi | Tiếng Việt |
| Arabic | ar | العربية |

- Default ticked: English, Greek, Chinese (simplified), Japanese, Korean, French, Spanish. The user should tick the languages of their own room.
- Store ticked languages in the menu's order, so lines always come out in the same order.
- For each ticked language, in order:
  - If it matches the language Whisper heard (compare the part before any hyphen), use the spoken words untranslated. Exception: zh-TW is always translated, because Whisper's "zh" output is usually simplified.
  - Otherwise translate. Source code = the language Whisper heard, or "en" if unknown.
  - Paste the line as soon as it is ready: `Español: texto aquí` followed by a newline (no label if "Write the language name first" is off). Pasting line by line lets listeners start reading before all languages finish.
  - If one language fails, write "(couldn't translate)" for that line and carry on.
- After the last line, paste one blank line, then restore the user's old clipboard. Save the old clipboard only once at the start, not before each line (see `keep` in Section 7.5).
- TranslateGemma prompt format: one user message whose content is a list holding a single item:
  `{"type": "text", "source_lang_code": "<source>", "target_lang_code": "<target>", "text": "<transcript>"}`
  Pass it through the tokenizer's chat template with `add_generation_prompt=True`.
- Important: the MLX conversion of TranslateGemma does not stop on its own. After loading, call `tokenizer.add_eos_token("<end_of_turn>")`. Also cut the output at the first `<end_of_turn>` in case it slips through.
- `max_tokens` = the larger of 200 and four times the input's character count.
- When multi-out is on, it replaces "Type it in" (the single output language is ignored).

### 7.5 Pasting

```
paste(text, restore=True, keep=None):
    old = keep if keep was given, else read the clipboard (pbpaste)
    put text on the clipboard (pbcopy, UTF-8)
    wait 0.05 s
    press Cmd+V (pynput keyboard controller)
    wait 0.3 s
    if restore is False: return old   (caller restores later)
    if old was not empty: put old back on the clipboard
```

- Run `pbcopy` and `pbpaste` with `LANG=en_US.UTF-8` and `LC_ALL=en_US.UTF-8` in their environment. Without it, Korean, Chinese, Japanese and accented text turn into garbage.
- Single-language and plain dictation add one trailing space after the text, so the next dictation does not run into it.
- "Paste last again" re-pastes the most recent result (for multi-out, all lines joined).

### 7.6 History

Append one JSON line per dictation to `history.jsonl` (write with `ensure_ascii=False` so non-Latin text stays readable):

```json
{"at": "2026-12-04 09:15:02", "seconds": 4.2, "took": 1.13, "lang": "es", "text": "Hola a todos."}
{"at": "...", "seconds": 3.1, "took": 2.0, "lang": "en", "text": "Buenos días a todos.", "translated_to": "Spanish", "said": "Good morning, everyone."}
{"at": "...", "seconds": 5.0, "took": 9.8, "lang": "en", "said": "Open your books.", "multi": {"en": "Open your books.", "es": "Abran sus libros.", "ja": "..."}}
```

`seconds` is the clip length; `took` is processing time from Whisper start to the end of pasting.

---

## 8. Files

All app data lives in `~/.mouthpiece/`:

| Path | What |
|---|---|
| `~/.mouthpiece/app/mouthpiece.py` | The app (one Python file, about 500 lines) |
| `~/.mouthpiece/venv/` | Python virtual environment |
| `~/.mouthpiece/Mouthpiece.app` | The signed app bundle that owns the mic permission (Section 10) |
| `~/.mouthpiece/config.json` | Settings (below) |
| `~/.mouthpiece/vocab.txt` | One name or term per line, to help Whisper spell them (English and Auto-detect only) |
| `~/.mouthpiece/history.jsonl` | Every transcript; stays on the Mac |
| `~/Library/LaunchAgents/com.example.mouthpiece.plist` | Starts the app at login |
| `~/Library/Logs/mouthpiece.log` | Log |

config.json, with defaults:

```json
{
  "language": "en",
  "output": null,
  "sounds": true,
  "multi": false,
  "multi_langs": ["en", "el", "zh-Hans", "ja", "ko", "fr", "es"],
  "multi_labels": true,
  "shortcuts": {"0": null, "E": "English", "J": "Japanese", "K": "Korean", "S": "Spanish", "C": "Simplified Chinese", "I": "Italian"}
}
```

- `language`: Whisper code, or null for Auto-detect.
- `output`: a language name as given to the translator ("Spanish", "Simplified Chinese", "Traditional Chinese", or anything typed into "Other…"), or null for Same as spoken.
- `shortcuts`: optional. Keys are a letter or digit; values a language name or null. Changes take effect after restart.
- Load by merging the file over the defaults; if the file is missing or broken, use the defaults.

vocab.txt is the user's own list: names of colleagues, students, places, technical terms. Start it empty or with a few of the user's own names.

---

## 9. Packages

Install into the venv:

```
mlx-whisper  mlx-lm  sounddevice  pynput  rumps  numpy
```

- `rumps`: menu bar app framework
- `pynput`: global key listener and the Cmd+V keypress
- `sounddevice`: microphone
- `mlx-whisper`: Whisper on Apple Silicon
- `mlx-lm`: Qwen and TranslateGemma on Apple Silicon (`huggingface_hub` comes with it, for the model downloads)

---

## 10. macOS permissions (the part that breaks)

Mouthpiece needs three permissions: Microphone (to record), Input Monitoring (to see Right Option from any app) and Accessibility (to press Cmd+V).

The trap: python.org's Python binary is built with the hardened runtime and without the microphone entitlement. If you run the app with it directly, macOS never asks for the mic and the recording is pure silence (RMS 0.0). No error appears.

The fix used here: build a small app bundle around a copy of the Python binary.

1. Copy `/Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/Contents/MacOS/Python` (adjust the version) to `~/.mouthpiece/Mouthpiece.app/Contents/MacOS/Mouthpiece`.
2. Write `Contents/Info.plist` with: `CFBundleIdentifier` com.example.mouthpiece, `CFBundleName` Mouthpiece, `CFBundleExecutable` Mouthpiece, `CFBundlePackageType` APPL, `CFBundleVersion` 1, `LSUIElement` true (no Dock icon), and `NSMicrophoneUsageDescription` "Mouthpiece listens only while you hold Right Option, and transcribes on this Mac."
3. Ad-hoc sign it: `codesign --force --deep -s - --identifier com.example.mouthpiece ~/.mouthpiece/Mouthpiece.app`
4. launchd runs that binary with `PYTHONPATH` set to the venv's `site-packages` folder, and the script path as its argument.

Rebuild the bundle only when the source Python binary has changed (keep a copy of it and compare with `cmp`). Every rebuild resets macOS's permission grants, so rebuilding on every install would make the user re-grant permissions each time.

After the first install, the user does this once: System Settings > Privacy & Security, add Mouthpiece (`~/.mouthpiece/Mouthpiece.app`; press Cmd+Shift+G in the file picker and paste the path) under Accessibility and under Input Monitoring. The mic prompt appears on its own the first time they record. Then restart the app.

The log line `clip Ns rms X` is the diagnostic: rms 0.0 means the mic is blocked.

---

## 11. Startup at login (launchd)

A LaunchAgent plist at `~/Library/LaunchAgents/com.example.mouthpiece.plist`:

- `Label`: com.example.mouthpiece
- `ProgramArguments`: the Mouthpiece.app binary, then `~/.mouthpiece/app/mouthpiece.py`
- `EnvironmentVariables`: `LANG=en_US.UTF-8`, `PYTHONPATH=<venv site-packages>`, `HF_HUB_OFFLINE=1`, `PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin`
- `RunAtLoad` true
- `KeepAlive` with `SuccessfulExit` false (restart after a crash, not after Quit)
- `ProcessType` Interactive
- stdout and stderr to `~/Library/Logs/mouthpiece.log`

Reload: `launchctl bootout gui/$(id -u)/com.example.mouthpiece` (ignore an error if not loaded), wait until `launchctl print` no longer finds it, then `launchctl bootstrap gui/$(id -u) <plist>`.

Restart after granting permissions: `launchctl kickstart -k gui/$(id -u)/com.example.mouthpiece`

---

## 12. Threads and locks

- Main thread: rumps event loop, menus, the 0.1 s icon timer (which also applies pending shortcut changes).
- Key listener thread (pynput): only sets state and flags; starts and stops recording under a lock.
- Warm-up thread: model loading at startup.
- One worker thread per dictation: transcribe, translate, paste, log. It sets the state back to ready in a `finally` block, so an error never leaves the app stuck on ✍️.
- Model loads and generations each sit behind their own lock (one for Qwen, one for TranslateGemma).
- Press logic: on Right Option press, if recording in hands-free mode, stop (and ignore the matching release); if ready and not already pressed, note the time and start recording. On release, if the hold was under 0.35 s, switch to hands-free and keep recording; otherwise stop.

---

## 13. Build plan

1. Check the Mac: Apple Silicon, macOS version, python.org Python installed. If not installed, tell the user to install it from python.org.
2. Write `mouthpiece.py` per Sections 5 to 8 and 12.
3. Write `install.sh` that:
   - copies mouthpiece.py into `~/.mouthpiece/app/`, and vocab.txt only if one is not already there
   - creates the venv if missing and installs the packages
   - downloads the three models with `huggingface_hub.snapshot_download` (print a line before each, with its size)
   - builds and signs Mouthpiece.app only when needed (Section 10)
   - writes the LaunchAgent and reloads it (Section 11)
   - ends with "CHECK: Mouthpiece is running" or "CHECK FAILED: see ~/Library/Logs/mouthpiece.log"
4. Run the install. Walk the user through the one-time permissions (Section 10).
5. Run the acceptance tests.

Build dictation first and test it before adding translation, then multi-out. Each layer is independent.

---

## 14. Acceptance tests

1. Menu bar shows ⏳, then 🎙 within about 30 s of login.
2. In TextEdit, hold Right Option, say "Testing one two three", release: the text appears at the cursor within about 2 s.
3. Copy a word, dictate something, then press Cmd+V: the copied word comes back (clipboard restored).
4. Tap Right Option quickly, speak for 10 s, tap again: the whole passage appears.
5. Hold Right Option without speaking: nothing is pasted, no "Thank you." appears.
6. Set I'm speaking to Spanish; dictate in Spanish: accented characters are correct (á, é, ñ, ¿).
7. Press Control + left Option + E (Purr sound, menu bar shows 🎙 EN); speak Spanish: English appears. Press Control + left Option + 0 (Bottle sound, tag disappears).
8. Control + left Option + J, speak English: Japanese characters appear, not question marks or boxes.
9. Set output to Spanish and speak Spanish: no translation runs (history entry has no `translated_to`).
10. Control + left Option + M; tick English, Spanish, French; speak one sentence: three labelled lines appear one at a time, then a blank line. Turn multi-out off again.
11. Add a colleague's unusual name to vocab.txt, dictate it in English: spelled correctly.
12. Turn Wi-Fi off and repeat test 2: still works.
13. Open history: one JSON line per dictation, non-Latin text readable.
14. Log shows `clip ... rms ...` with rms above 0.0.

---

## 15. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Nothing pasted, log shows rms 0.0 | Mic blocked; app running as plain Python | Use the Mouthpiece.app bundle (Section 10); turn on Mouthpiece under Microphone |
| Right Option does nothing | Input Monitoring not granted | Grant it, then kickstart |
| Text never appears but history fills | Accessibility not granted | Grant it, then kickstart |
| Asian or accented text garbled | pbcopy without UTF-8 locale | Set LANG and LC_ALL for pbcopy and pbpaste |
| Permissions keep disappearing | Bundle rebuilt every install | Rebuild only when Python changes |
| Multi-out hangs or produces endless text | TranslateGemma end token not set | `tokenizer.add_eos_token("<end_of_turn>")` |
| Option + letter shortcuts do nothing | Matching by character | Match by virtual key code (Section 5.2) |
| First dictation after picking a language is slow | Translator loads on first use | Load it on a background thread as soon as the language is picked |

---

## 16. Ideas not built yet (version 2)

- A cleanup pass that removes "um" and fixes punctuation.
- Remember the output language per app (for example Spanish in Mail, English in Slack).
- Use TranslateGemma for single-language translation too, so only one translator sits in memory.
