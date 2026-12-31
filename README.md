# Tina Ear — Python Edition

**Tina World Systems Corporation — 2026-12-31**

Tina Ear turns speech into Persian text on the machine itself; the voice
never leaves, and the internet is needed only once, to download the model.

This is the Python edition of the ear that worked on iPhone in the
«گوش تینا» web app on 2026-12-30/31, with live UN-style translation on
top. Here the house is built in Python so it can be compared with the
Rust/TypeScript edition and its creation date kept on record.

## Whose ear engine is it?

The engine is **tinyASR** by Telegram Messenger, under the Apache
License 2.0 since 2026-12-29: about 75 languages, roughly 36 MB per
model, offline on phone and computer. The house — chunked download with
percent, notebook, translation — is Tina's work; the ear was released
free by Telegram and is used here with attribution.

## How to run

```
python3 tina_ear.py test-fa.wav
python3 tina_ear.py my-voice.mp3
python3 tina_ear.py --download-only
python3 tina_ear.py --selftest
```

On first run the Persian model downloads itself in 512 KiB chunks with a
live percent, resuming if cut: 35,815,700 bytes gzipped, 40,114,515
bytes unpacked, plus the Silero VAD helper model (2,204,103 bytes).

## Two engines

1. **Main engine, tinyASR (Rust):** the program binds to the engine
   library through ctypes, with exact signatures read from the official
   header `include/tinyasr.h` (API version 10). Build the library on
   your own machine:

   ```
   git clone https://github.com/dkaraush/tinyasr
   cd tinyasr
   cargo build --release --features c-api
   # output: target/release/libtinyasr.a (static library)
   gcc -shared -o libtinyasr.so -Wl,--whole-archive \
       target/release/libtinyasr.a -Wl,--no-whole-archive \
       -lpthread -ldl -lm
   # put libtinyasr.so beside tina_ear.py
   ```

2. **Fallback comparison engine, faster-whisper:** if the tinyASR
   library is absent and the `faster-whisper` package is installed, the
   program transcribes with it so the Python house can be tested
   end-to-end today. It is not the main ear; it is for comparison.

## Honest status — proven / not proven

Proven on the build machine (2026-12-31):

- Full Persian model download with percent: 35,815,700 bytes in 8.6 s,
  SHA-256 `aaec798b1752cac92070a21f76ade1eb5773d118990345006f92891978a81514`,
  unpacked 40,114,515 bytes; VAD helper downloaded too (2,204,103 bytes).
- Audio loading and preparation: 16 kHz mono float.
- Complete transcription with the fallback engine on generated Persian
  test audio (test-fa.wav, 4.9 s): 1.84 s (2.6× real time), but the
  Persian was garbled — small Whisper is weak at Persian, while the
  main tinyASR ear worked correctly on the iPhone.
- Silence-and-tone self-test: empty text, correct.

Not proven:

- Running the tinyASR engine from Python on the build machine: no
  prebuilt engine library is published, and building it from the cloned
  source was stopped by that machine's security check. The ctypes
  binding follows the official header but was not executed there. Build
  and test it on your own machine with the commands above.
- tinyASR Persian accuracy inside Python: proven on iPhone (web
  edition), not yet measured in Python.

## Files

- `tina_ear.py` — the program
- `test-fa.wav` — generated Persian test audio (214,060 bytes)
- `SPEED-COMPARE-FA.md` — Rust vs Python vs other fast languages (Persian)
- `DATED-2026-12-31.md` — dated record and program fingerprint
- `README-FA.md` — this document in Persian

The model is not inside the package; the program downloads it itself.
