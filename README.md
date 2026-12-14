# Mouthpiece

Free, local push-to-talk dictation for macOS. Hold Right Option, talk, let go, and the words are typed at the cursor in whatever app is in front. Optional translation into another language before it types, and a multi-out mode that writes one sentence in several languages at once (built for a multilingual classroom).

Everything runs on your Mac. No audio or text leaves it, there's no account, and there's no per-word cost. After the models download once, it works with Wi-Fi off.

One Python file, about 500 lines. In daily use since November 2026.

## How it works

```
Hold Right Option -> mic records 16 kHz mono into memory
Release           -> silence check (too short or too quiet = discard)
                  -> Whisper large-v3-turbo on MLX (speech to text, about 1 s for a 5 s clip on an M2)
                  -> drop Whisper's silence hallucinations ("Thank you.", "Thanks for watching!")
                  -> optional: translate with a small local model
                  -> paste: save clipboard, put text on it, press Cmd+V, restore clipboard
```

Pasting through the clipboard is why it works in every app. The menu bar icon shows the state: ⏳ loading, 🎙 ready, 🔴 recording, ✍️ transcribing.

## The three models

All from `mlx-community` on Hugging Face, run with Apple's MLX framework.

| Job | Model | Size | Speed on an M2 |
|---|---|---|---|
| Speech to text | `whisper-large-v3-turbo` | about 1.6 GB | about 1 s per 5 s clip |
| Translate to one language | `Qwen3-4B-Instruct-2507-4bit` | about 2.3 GB | about 1 s a sentence |
| Translate to many (multi-out) | `translategemma-4b-it-4bit` | about 2.1 GB | about 2 s a language |

The translators load only when you turn translation on.

## Things that took a while to figure out

These are the parts people usually ask about.

1. The mic records pure silence. python.org's Python is built with the hardened runtime and without the microphone entitlement, so macOS never prompts for the mic and you get RMS 0.0 with no error. The fix: copy the Python binary into a tiny `Mouthpiece.app` bundle with its own `NSMicrophoneUsageDescription`, ad-hoc sign it, and have launchd run that binary with `PYTHONPATH` pointing at the venv. Only rebuild the bundle when Python itself changes, because every rebuild resets the privacy grants.
2. Option + letter shortcuts do nothing. With Option held, macOS turns letters into special characters (Option+E is a dead key), and other keyboard layouts move letters around. Match shortcuts by virtual key code, not by character.
3. Korean, Chinese and accented text come out as garbage. `pbcopy` and `pbpaste` need `LANG=en_US.UTF-8` and `LC_ALL=en_US.UTF-8` in their environment.
4. TranslateGemma never stops generating. The MLX conversion doesn't stop on its own: call `tokenizer.add_eos_token("<end_of_turn>")` after loading, and cut the output at the first `<end_of_turn>` anyway.
5. Whisper can't translate out of English. Its built-in translate only goes into English, and forcing the spoken language to Japanese on English speech does nothing useful. That's why translation is a separate model.
6. Whisper hears "Thank you." in silence. Discard clips under 0.3 s or below an RMS of 0.003, and drop a short list of known hallucinations.
7. A vocabulary hint helps names. Whisper's `initial_prompt` set to `"Vocabulary: name1, name2, ..."` fixes spelling of names, but only for English and auto-detect; it hurts other languages.
8. Menu changes from the key listener crash rumps. The pynput listener runs on a background thread, so it only sets a flag, and a 0.1 s timer on the main thread applies it.

Model notes from testing: Qwen3-4B was good for English, Spanish, French, Portuguese, Italian, German, Japanese, Chinese and Korean, and produced nonsense for Basque, Estonian and Lithuanian. Bigger general models through Ollama were either over a minute per sentence or mixed English into Japanese and Korean. TranslateGemma beat Qwen on classroom sentences (it used the plural "you" for a class in Spanish and French, and got Greek vocabulary right), but it still slips now and then: good enough to help listeners follow, not for anything printed.

## Controls

- Hold Right Option: record while held, type on release.
- Tap Right Option quickly (under 0.35 s): hands-free; tap again to stop.
- Control + left Option + E, S, J, K, C, I: type the output in English, Spanish, Japanese, Korean, Chinese (simplified), Italian. Control + left Option + 0 goes back to what you said. Remap these in `~/.mouthpiece/config.json`.
- Control + left Option + M: multi-out on or off. Tick the languages in the menu; each one is pasted on its own line as soon as it's ready, labelled in its own language (`Español: ...`, `日本語: ...`).
- Menu: spoken language (or auto-detect), output language (or type any language name under "Other…"), sounds, paste last again, edit vocabulary, open history.

## Install

Needs an Apple Silicon Mac (M1 or later), macOS 14 or later, Python 3.12 or 3.13 from python.org, about 7 GB of disk for the models, and 16 GB of memory recommended (8 GB is fine for dictation alone).

```
git clone https://github.com/kramermusician/mouthpiece.git && bash mouthpiece/install.sh
```

The installer is safe to run twice. It sets up a venv in `~/.mouthpiece/`, downloads the models (about 6 GB, so the first run takes a while), builds the signed app bundle, and starts it at login with launchd. Mouthpiece won't work until you do the permission steps below.

## macOS permissions (you have to do these by hand)

macOS won't let an installer grant these, so you do them once after the first install. Mouthpiece needs three:

| Permission | Why | What happens without it |
|---|---|---|
| Microphone | to record while you hold Right Option | recordings are silent and nothing is typed |
| Input Monitoring | to notice Right Option while another app is in front | holding Right Option does nothing |
| Accessibility | to press Cmd+V for you so the text lands at the cursor | transcripts are saved to history but never typed |

Steps:

1. Open System Settings > Privacy & Security > Accessibility.
2. Click the + button at the bottom of the list (you may need to enter your Mac password).
3. In the file picker, press Cmd+Shift+G, paste `~/.mouthpiece/Mouthpiece.app`, press Return, then click Open. The folder is hidden, which is why you paste the path instead of browsing to it.
4. Make sure the switch next to Mouthpiece is on.
5. Go back to Privacy & Security, open Input Monitoring, and do steps 2 to 4 again.
6. Restart Mouthpiece so it picks up the new permissions. The installer prints this command at the end; with the default name it is:
   ```
   launchctl kickstart -k gui/$(id -u)/local.mouthpiece
   ```
   (If you installed with `MOUTHPIECE_ID=...`, put that name in place of `local.mouthpiece`.)
7. Click into any text box, hold Right Option and say something. The first time, macOS asks whether Mouthpiece may use the microphone: click Allow. If you missed the prompt, turn Mouthpiece on under Privacy & Security > Microphone and restart it again (step 6).

The entry is called Mouthpiece, not Python, and that's on purpose. python.org's Python can't get microphone access on its own (see "Things that took a while to figure out", item 1), so the installer wraps it in its own small app.

Running the installer again keeps your permissions. The exception is when you've updated Python from python.org: the installer then rebuilds the app, and macOS treats it as a new app. Remove the old Mouthpiece entries with the minus button and do the steps again.

### If it still doesn't work

| What you see | Which permission | Fix |
|---|---|---|
| Menu bar stays on ⏳ for more than a minute | none: the models are still loading or failed | check the log (below) |
| Holding Right Option doesn't turn the icon 🔴 | Input Monitoring | turn it on, then restart (step 6) |
| Icon goes 🔴 then ✍️, but nothing is typed and the history fills up | Accessibility | turn it on, then restart |
| Nothing is typed and the log shows `rms 0.0` | Microphone | turn it on under Microphone, then restart |

The log is `~/Library/Logs/mouthpiece.log`. Each recording adds a line like `clip 4.2s rms 0.0213`. If it says rms 0.0, macOS is blocking the mic.

Your settings live in `~/.mouthpiece/config.json`, your name list in `~/.mouthpiece/vocab.txt`, and every transcript in `~/.mouthpiece/history.jsonl` (local only).

## Building your own

[SPEC.md](SPEC.md) is a full build specification written so you can hand it to an AI coding assistant and get the same app: every model, prompt, key code, timing, file and permission step, plus a build order and 14 acceptance tests. `mouthpiece.py` and `install.sh` are the working reference build.

## Licenses

The code here is MIT licensed (see LICENSE). The models are downloaded from Hugging Face at install and carry their own terms: Whisper (MIT), Qwen3 (Apache 2.0), TranslateGemma (Gemma Terms of Use).
