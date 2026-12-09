"""オリジナルBGM（著作権フリー・自作）を生成する。

落ち着いたローファイ風のループ：エレピ風コード＋柔らかいパッド＋控えめなベース。
ナレーションの邪魔をしないよう、テンポは遅め・高音は控えめ。
使い方: python src/make_bgm.py assets/bgm/loop_a.wav [seed]
差し替えたいときは assets/bgm/ に好きな mp3/wav を置けば、そちらが優先して使われる。
"""
import sys
import wave

import numpy as np

SR = 44100


def note_freq(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def env(length, a=0.02, r=0.6):
    t = np.arange(length) / SR
    e = np.minimum(1.0, t / a) * np.exp(-t / r)
    return e


def epiano(freq, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = (np.sin(2 * np.pi * freq * t)
            + 0.35 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t * 3)
            + 0.12 * np.sin(2 * np.pi * 3 * freq * t) * np.exp(-t * 5))
    trem = 1 + 0.15 * np.sin(2 * np.pi * 4.5 * t)
    return tone * env(n, 0.01, 1.4) * trem


def pad(freqs, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for f in freqs:
        for det in (-0.6, 0.0, 0.6):
            out += np.sin(2 * np.pi * (f + det) * t + np.random.rand() * 6)
    a = np.minimum(1, t / 1.5) * np.minimum(1, (dur - t) / 1.5)
    return out * a / (len(freqs) * 3)


def bass(freq, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * freq * t) * env(n, 0.02, 0.9)


def lowpass(x, alpha=0.08):
    y = np.zeros_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += alpha * (x[i] - acc)
        y[i] = acc
    return y


def build(seed=0):
    rng = np.random.default_rng(seed)
    bpm = 72
    beat = 60 / bpm
    bar = beat * 4
    # Fmaj7 - Em7 - Dm7 - Cmaj7 系の穏やかな進行（MIDIノート）
    progs = [
        [[53, 57, 60, 64], [52, 55, 59, 62], [50, 53, 57, 60], [48, 52, 55, 59]],
        [[50, 53, 57, 60], [55, 59, 62, 65], [48, 52, 55, 59], [57, 60, 64, 67]],
    ]
    prog = progs[seed % len(progs)]
    loops = 4  # 4小節×4周 ≒ 53秒
    total = int(bar * len(prog) * loops * SR) + SR * 2
    out = np.zeros(total)
    pos = 0.0
    for _ in range(loops):
        for chord in prog:
            i = int(pos * SR)
            p = pad([note_freq(n) for n in chord], bar)
            out[i:i + len(p)] += 0.5 * p
            b = bass(note_freq(chord[0] - 12), bar * 0.9)
            out[i:i + len(b)] += 0.35 * b
            # エレピ：拍ごとに和音の一部をゆったり鳴らす
            for k in range(4):
                if rng.random() < 0.75:
                    sub = rng.choice(chord, size=2, replace=False)
                    for n in sub:
                        e = epiano(note_freq(n + 12), beat * 2)
                        j = i + int((k * beat + rng.uniform(0, 0.03)) * SR)
                        out[j:j + len(e)] += 0.18 * e[: max(0, min(len(e), total - j))]
            pos += bar
    # 軽いノイズ（レコード風）とローパスで角を取る
    out += 0.004 * rng.standard_normal(total)
    out = lowpass(out, 0.12)
    out = out[: int(pos * SR)]
    # ループのつなぎ目を自然に（端を短くクロスフェード）
    fade = int(0.5 * SR)
    out[:fade] *= np.linspace(0, 1, fade)
    out[-fade:] *= np.linspace(1, 0, fade)
    out /= np.max(np.abs(out)) + 1e-9
    return (out * 0.8 * 32767).astype(np.int16)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "assets/bgm/loop_a.wav"
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    data = build(seed)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())
    print("saved", path, len(data) / SR, "sec")


if __name__ == "__main__":
    main()
