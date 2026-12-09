"""オリジナルBGM（自作・著作権フリー）を生成する。

明るめのポップ調ループ：長調のコード進行、8分音符のエレピ・アルペジオ、ベル系の短いメロディ、
軽いキック・クラップ・シェイカー。

倍速再生前提：ポッドキャストアプリの2倍速は音程を保ったまま速さだけ2倍にするので、
ふつうの速さ（約108BPM）で作った曲を、同じ方式で0.5倍に引き伸ばして保存する。
アプリで2倍速にすると、ちょうど元のテンポで聞こえる。

使い方: python src/make_bgm.py assets/bgm/loop_a.wav [seed] [tempo_factor]
  tempo_factor 既定 0.5（1.0 にすると等倍で聞く人向け）
差し替えたいときは assets/bgm/ に好きな mp3/wav を置けば、そちらが優先して使われる。
"""
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 44100


def nf(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def adsr(n, a=0.005, d=0.15, s=0.3, r=0.1):
    t = np.arange(n) / SR
    dur = n / SR
    e = np.where(t < a, t / a, s + (1 - s) * np.exp(-(t - a) / d))
    rel = np.clip((dur - t) / r, 0, 1)
    return e * rel


def epiano(f, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 6)
         + 0.2 * np.sin(2 * np.pi * 4 * f * t) * np.exp(-t * 10))
    return x * adsr(n, 0.004, 0.25, 0.15, 0.05)


def bell(f, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    mod = np.sin(2 * np.pi * f * 3.5 * t) * 2.0 * np.exp(-t * 4)
    return np.sin(2 * np.pi * f * t + mod) * adsr(n, 0.002, 0.35, 0.0, 0.05)


def bass(f, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t)
    return x * adsr(n, 0.005, 0.2, 0.6, 0.04)


def kick(rng):
    n = int(0.25 * SR)
    t = np.arange(n) / SR
    f = 110 * np.exp(-t * 25) + 45
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 14)


def clap(rng):
    n = int(0.18 * SR)
    t = np.arange(n) / SR
    return rng.standard_normal(n) * np.exp(-t * 28) * 0.6


def shaker(rng):
    n = int(0.06 * SR)
    t = np.arange(n) / SR
    x = rng.standard_normal(n)
    x = np.diff(np.concatenate([[0], x]))  # 高域寄りに
    return x * np.exp(-t * 60) * 0.25


def put(out, i, x, g):
    j = min(len(out), i + len(x))
    if i < len(out):
        out[i:j] += g * x[: j - i]


def build(seed=0, bpm=108):
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    e8 = beat / 2
    # 長調の明るい進行（I–V–vi–IV と IV–V–iii–vi–ii–V–I 系）
    progs = [
        [(62, [62, 66, 69, 73]), (69, [61, 64, 69, 73]), (71, [62, 66, 71, 74]), (67, [62, 67, 71, 74])],  # D A Bm G
        [(65, [65, 69, 72, 76]), (67, [65, 67, 71, 74]), (64, [64, 67, 71, 76]), (69, [64, 69, 72, 76]),
         (62, [62, 65, 69, 72]), (67, [62, 65, 67, 71]), (60, [60, 64, 67, 72]), (60, [60, 64, 67, 71])],  # C調
    ]
    prog = progs[seed % len(progs)]
    bars = 16
    total = int(bars * 4 * beat * SR) + SR
    out = np.zeros(total)
    melody_scale = sorted({n + 12 for _, ch in prog for n in ch})
    for b in range(bars):
        root, chord = prog[b % len(prog)]
        i0 = int(b * 4 * beat * SR)
        # ベース：ルートとオクターブを跳ねる
        for k, off in enumerate([0, 0, 12, 0, 0, 12, 0, 7]):
            put(out, i0 + int(k * e8 * SR), bass(nf(root - 24 + off), e8 * 0.9), 0.30)
        # エレピ：8分のアルペジオ
        pat = [0, 1, 2, 3, 2, 1, 2, 3]
        for k, p in enumerate(pat):
            put(out, i0 + int(k * e8 * SR), epiano(nf(chord[p]), e8 * 1.6), 0.16)
        # ベル：ときどき短いフレーズ
        if b % 2 == 1:
            for k in range(4):
                if rng.random() < 0.7:
                    n = rng.choice(melody_scale[-6:])
                    put(out, i0 + int((k * 2 + 1) * e8 * SR), bell(nf(n), e8 * 2), 0.10)
        # リズム（序盤2小節はリズム控えめで入る）
        if b >= 2:
            for q in range(4):
                if q in (0, 2):
                    put(out, i0 + int(q * beat * SR), kick(rng), 0.45)
                if q in (1, 3):
                    put(out, i0 + int(q * beat * SR), clap(rng), 0.12)
            for k in range(8):
                put(out, i0 + int(k * e8 * SR), shaker(rng), 0.5 if k % 2 else 0.3)
    out = out[: int(bars * 4 * beat * SR)]
    fade = int(0.3 * SR)
    out[:fade] *= np.linspace(0, 1, fade)
    out[-fade:] *= np.linspace(1, 0, fade)
    out /= np.max(np.abs(out)) + 1e-9
    return (out * 0.85 * 32767).astype(np.int16)


def write_wav(path, data):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


def main():
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "assets/bgm/loop_a.wav")
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    factor = float(sys.argv[3]) if len(sys.argv) > 3 else 0.5
    data = build(seed)
    if abs(factor - 1.0) < 1e-6:
        write_wav(path, data)
    else:
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "raw.wav"
            write_wav(raw, data)
            # 音程を変えずに速さだけ変える（アプリの倍速再生と同じ方式の逆）
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw),
                            "-af", f"atempo={factor}", str(path)], check=True)
    print("saved", path)


if __name__ == "__main__":
    main()
