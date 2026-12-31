#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
گوش تینا — نسخهٔ پایتون (Tina Ear, Python edition)
Tina World Systems Corporation — 2026-12-31

Ear engine: tinyASR by Telegram Messenger (Apache License 2.0).
The engine itself is a Rust library; this Python program is the house
around it: it downloads the Persian model once (chunked, with percent),
loads audio as 16 kHz mono float, and calls the engine through its
C API (ctypes) so the voice never leaves the machine.

Usage:
    python3 tina_ear.py <audio-file> [--lang fa] [--model PATH] [--lib PATH]
    python3 tina_ear.py --download-only
    python3 tina_ear.py --selftest
"""

import argparse
import ctypes
import gzip
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.request
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_BASE = "https://dkaraush.github.io/tinyasr/models"
# Persian model, verified 2026-12-30/31: 35,815,700 bytes gzipped.
KNOWN_SIZES = {"fa": 35_815_700}
CHUNK = 512 * 1024  # 512 KiB, same chunk size as the web app


def fa_num(n):
    return f"{n:,}".replace(",", "٬")


def model_paths(lang):
    gz = os.path.join(HERE, "models", f"{lang}.tzf.gz")
    raw = os.path.join(HERE, "models", f"{lang}.tzf")
    return gz, raw


def download_model(lang="fa", force=False):
    """Download the model in chunks with a live percent; resume if cut."""
    gz, raw = model_paths(lang)
    os.makedirs(os.path.dirname(gz), exist_ok=True)
    if os.path.exists(raw) and not force:
        print(f"مدل آماده است: {raw} ({fa_num(os.path.getsize(raw))} بایت)")
        download_vad()
        return raw
    url = f"{MODEL_BASE}/{lang}.tzf.gz"
    done = os.path.getsize(gz) if os.path.exists(gz) and not force else 0
    headers = {"Accept-Encoding": "identity"}
    if done:
        headers["Range"] = f"bytes={done}-"
        print(f"ادامهٔ دانلود از {fa_num(done)} بایت…")
    req = urllib.request.Request(url, headers=headers)
    t0 = time.time()
    with urllib.request.urlopen(req) as resp:
        total = KNOWN_SIZES.get(lang)
        cr = resp.headers.get("Content-Range", "")
        if "/" in cr:
            total = int(cr.rsplit("/", 1)[1])
        elif resp.headers.get("Content-Length"):
            total = done + int(resp.headers["Content-Length"])
        mode = "ab" if done and resp.status == 206 else "wb"
        if mode == "wb":
            done = 0
        with open(gz, mode) as f:
            while True:
                block = resp.read(CHUNK)
                if not block:
                    break
                f.write(block)
                done += len(block)
                if total:
                    pct = done * 100 // total
                    bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
                    print(f"\rدانلود گوش: {bar} {pct}٪  "
                          f"({fa_num(done)} از {fa_num(total)} بایت)",
                          end="", flush=True)
    print()
    size = os.path.getsize(gz)
    sha = hashlib.sha256(open(gz, "rb").read()).hexdigest()
    print(f"دانلود تمام شد: {fa_num(size)} بایت در {time.time()-t0:.1f} ثانیه")
    print(f"SHA-256: {sha}")
    # Decompress once; the engine loads the raw .tzf.
    with gzip.open(gz, "rb") as fin, open(raw, "wb") as fout:
        shutil.copyfileobj(fin, fout, 1024 * 1024)
    print(f"مدل باز شد: {fa_num(os.path.getsize(raw))} بایت")
    download_vad()
    return raw


def download_vad():
    """Silero VAD helper model the engine needs beside the language model."""
    vad_gz = os.path.join(HERE, "models", "silero_vad.onnx.gz")
    vad = os.path.join(HERE, "models", "silero_vad.onnx")
    if os.path.exists(vad):
        return vad
    url = f"{MODEL_BASE}/silero_vad.onnx.gz"
    req = urllib.request.Request(url, headers={"Accept-Encoding": "identity"})
    with urllib.request.urlopen(req) as resp, open(vad_gz, "wb") as f:
        shutil.copyfileobj(resp, f, CHUNK)
    with gzip.open(vad_gz, "rb") as fin, open(vad, "wb") as fout:
        shutil.copyfileobj(fin, fout, 1024 * 1024)
    print(f"مدل کمکی VAD آماده شد: {fa_num(os.path.getsize(vad))} بایت")
    return vad


def load_audio_16k_mono(path):
    """Return (list of float samples in [-1,1], seconds). 16 kHz mono."""
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path, "rb") as w:
                rate, ch, width, n = (w.getframerate(), w.getnchannels(),
                                      w.getsampwidth(), w.getnframes())
                frames = w.readframes(n)
            if rate == 16000 and ch == 1 and width == 2:
                ints = struct.unpack(f"<{n}h", frames)
                return [v / 32768.0 for v in ints], n / 16000.0
        except wave.Error:
            pass
    # Any other format / rate: ffmpeg converts (it is on most machines).
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg پیدا نشد؛ فایل WAV با ۱۶ کیلوهرتز تک‌کاناله بده.")
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000",
         "-f", "f32le", "-"],
        capture_output=True)
    if proc.returncode != 0:
        raise SystemExit("ffmpeg نتوانست فایل صدا را بخواند:\n" +
                         proc.stderr.decode("utf-8", "replace")[:500])
    data = proc.stdout
    n = len(data) // 4
    samples = list(struct.unpack(f"<{n}f", data[: n * 4]))
    return samples, n / 16000.0


class TinyAsrEngine:
    """ctypes binding to the tinyASR C API, version 10
    (include/tinyasr.h in dkaraush/tinyasr, read 2026-12-31):

        tinyasr_models* tinyasr_load_file(const char* asr_path,
                                          const char* vad_path,
                                          char* err, size_t err_len);
        tinyasr_file* tinyasr_file_new(const tinyasr_models* m,
                                       const char* lang, uint32_t beam,
                                       char* err, size_t err_len);
        void tinyasr_file_push(tinyasr_file* f, const float* pcm, size_t n);
        void tinyasr_file_finish(tinyasr_file* f);
        const char* tinyasr_file_next(tinyasr_file* f);  // JSON pieces
        void tinyasr_file_free(tinyasr_file* f);
        void tinyasr_free(tinyasr_models* m);

    Audio: mono float, 16 kHz, [-1, 1]. One language per recognition.
    The Rust build produces a static library (libtinyasr.a); for ctypes
    it must be linked into a shared library first (see README-FA.md).
    """

    CANDIDATES = ["libtinyasr.so", "libtinyasr.dylib", "tinyasr.dll"]

    def __init__(self, lib_path=None, lang="fa"):
        self.lang = lang
        self.lib = None
        tried = []
        paths = [lib_path] if lib_path else []
        paths += [os.path.join(HERE, c) for c in self.CANDIDATES]
        paths += [os.path.join(HERE, "lib", c) for c in self.CANDIDATES]
        paths += self.CANDIDATES
        for p in paths:
            if not p:
                continue
            try:
                self.lib = ctypes.CDLL(p)
                self.lib_path = p
                break
            except OSError as e:
                tried.append(f"{p}: {e}")
        if self.lib is None:
            raise EngineMissing(tried)
        self._bind()

    def _bind(self):
        lib = self.lib
        lib.tinyasr_load_file.restype = ctypes.c_void_p
        lib.tinyasr_load_file.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                          ctypes.c_char_p, ctypes.c_size_t]
        lib.tinyasr_file_new.restype = ctypes.c_void_p
        lib.tinyasr_file_new.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                         ctypes.c_uint32, ctypes.c_char_p,
                                         ctypes.c_size_t]
        lib.tinyasr_file_push.restype = None
        lib.tinyasr_file_push.argtypes = [ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_float),
                                          ctypes.c_size_t]
        lib.tinyasr_file_finish.restype = None
        lib.tinyasr_file_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_next.restype = ctypes.c_char_p
        lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_free.restype = None
        lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_free.restype = None
        lib.tinyasr_free.argtypes = [ctypes.c_void_p]

    def transcribe(self, model_path, samples):
        import json
        vad = os.path.join(HERE, "models", "silero_vad.onnx")
        err = ctypes.create_string_buffer(512)
        models = self.lib.tinyasr_load_file(
            model_path.encode(), vad.encode(), err, len(err))
        if not models:
            raise SystemExit("موتور نتوانست مدل را باز کند: " +
                             err.value.decode("utf-8", "replace"))
        try:
            f = self.lib.tinyasr_file_new(
                models, self.lang.encode(), 0, err, len(err))
            if not f:
                raise SystemExit("موتور جلسه نساخت: " +
                                 err.value.decode("utf-8", "replace"))
            try:
                step = 16000  # 1 s pieces
                for i in range(0, len(samples), step):
                    piece = samples[i:i + step]
                    arr = (ctypes.c_float * len(piece))(*piece)
                    self.lib.tinyasr_file_push(f, arr, len(piece))
                self.lib.tinyasr_file_finish(f)
                words = []
                while True:
                    nxt = self.lib.tinyasr_file_next(f)
                    if not nxt:
                        break
                    for piece in json.loads(nxt.decode("utf-8", "replace")):
                        if piece.get("text"):
                            words.append(piece["text"])
                return " ".join(words).strip()
            finally:
                self.lib.tinyasr_file_free(f)
        finally:
            self.lib.tinyasr_free(models)


class WhisperEngine:
    """Fallback comparison engine: faster-whisper (Python package).

    This is NOT tinyASR. It exists so the Python house can be tested
    end-to-end today and its speed compared honestly. The real Tina
    ear is tinyASR (Rust) above; Whisper models are bigger and, for
    Persian, usually weaker at the same size.
    """

    def __init__(self, size="base"):
        from faster_whisper import WhisperModel
        self.size = size
        self.model = WhisperModel(size, device="cpu", compute_type="int8")

    def transcribe(self, model_path, samples):
        import numpy as np
        audio = np.array(samples, dtype=np.float32)
        segments, info = self.model.transcribe(audio, language="fa")
        return "".join(s.text for s in segments).strip()


class EngineMissing(Exception):
    def __init__(self, tried):
        self.tried = tried
        super().__init__("libtinyasr پیدا نشد")


def main():
    ap = argparse.ArgumentParser(description="گوش تینا — نسخهٔ پایتون")
    ap.add_argument("audio", nargs="?", help="فایل صدا (wav/mp3/…)")
    ap.add_argument("--lang", default="fa", help="زبان مدل (پیش‌فرض fa)")
    ap.add_argument("--model", help="مسیر مدل .tzf آماده")
    ap.add_argument("--lib", help="مسیر کتابخانهٔ موتور libtinyasr")
    ap.add_argument("--download-only", action="store_true",
                    help="فقط مدل را دانلود کن")
    ap.add_argument("--selftest", action="store_true",
                    help="تست با صدای ساخته‌شده (سکوت + بوق)")
    ap.add_argument("--engine", choices=["auto", "tinyasr", "whisper"],
                    default="auto",
                    help="موتور: tinyasr (اصلی) یا whisper (جایگزین مقایسه)")
    ap.add_argument("--whisper-size", default="base",
                    help="اندازهٔ مدل whisper جایگزین (tiny/base/small)")
    args = ap.parse_args()

    model = args.model or download_model(args.lang)
    if args.download_only:
        return 0

    if args.selftest:
        import math
        samples = [0.0] * 16000 + [
            0.3 * math.sin(2 * math.pi * 440 * i / 16000)
            for i in range(16000)] + [0.0] * 16000
        seconds = 3.0
        print("تست داخلی: ۳ ثانیه سکوت و بوق (حرفی نیست؛ متن باید خالی باشد)")
    elif args.audio:
        samples, seconds = load_audio_16k_mono(args.audio)
        print(f"صدا: {seconds:.1f} ثانیه، {fa_num(len(samples))} نمونه")
    else:
        ap.print_help()
        return 2

    engine = None
    if args.engine in ("auto", "tinyasr"):
        try:
            engine = TinyAsrEngine(args.lib, lang=args.lang)
            print("موتور: tinyASR (Rust) — گوش اصلی تینا")
        except EngineMissing as e:
            if args.engine == "tinyasr":
                print("\n⚠ موتور گوش (libtinyasr) روی این ماشین نیست.")
                print("مدل و صدا آماده‌اند؛ فقط کتابخانهٔ موتور کم است.")
                print("ساختنش: README-FA.md را ببین (cargo build --release).")
                for t in e.tried[:4]:
                    print("  tried:", t)
                return 3
            print("موتور tinyASR نیست؛ سراغ جایگزین مقایسه (Whisper) می‌روم…")
    if engine is None:
        try:
            engine = WhisperEngine(args.whisper_size)
            print(f"موتور جایگزین: faster-whisper {args.whisper_size} "
                  "(برای مقایسه؛ گوش اصلی tinyASR است)")
        except ImportError:
            print("\n⚠ نه موتور tinyASR هست نه faster-whisper.")
            print("نصب جایگزین: pip install faster-whisper")
            return 3

    t0 = time.time()
    text = engine.transcribe(model, samples)
    dt = time.time() - t0
    print(f"\nمتن ({dt:.2f} ثانیه برای {seconds:.1f} ثانیه صدا، "
          f"{seconds/max(dt,1e-9):.1f}× سرعت واقعی):")
    print(text if text else "(خالی)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
