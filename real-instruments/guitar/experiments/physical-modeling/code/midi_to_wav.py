"""用 Karplus-Strong 合成器把 MIDI 渲染成 wav

用法: python midi_to_wav.py 输入.mid 输出.wav [--speed 1.0]
依赖: pip install numpy scipy mido ；并与 karplus_strong.py 放在同一目录
"""
import argparse
import numpy as np
import mido
from scipy.signal import lfilter, iirpeak
from scipy.io import wavfile
from karplus_strong import pluck, midi, FS

RELEASE = 0.7      # 音符结束后弦继续淡出的时间(秒)，模拟手指按停/自然衰减
STAGGER = 0.012    # 同时发声的和弦音，从低到高依次错开的间隔(秒)，模拟扫/拨弦


def read_notes(path, speed=1.0):
    """返回 [(起始秒, 时长秒, 音高, 力度)]，自动处理 tempo 变化。"""
    mid = mido.MidiFile(path)
    notes, active, t = [], {}, 0.0
    for msg in mid:   # 迭代 MidiFile 会合并所有轨道，time 已换算成秒（含 tempo 变化）
        t += msg.time / speed
        if msg.type == "note_on" and msg.velocity > 0:
            active.setdefault(msg.note, []).append((t, msg.velocity))
        elif msg.type in ("note_off", "note_on") and active.get(msg.note):
            s, v = active[msg.note].pop(0)
            notes.append((s, t - s, msg.note, v))
    return sorted(notes)


def add_body_resonance(y):
    """极简的吉他箱体共鸣：在 ~100Hz(空气腔) 和 ~215Hz(面板) 叠加两个窄带共振。"""
    out = y.copy()
    for f0, q, g in [(100, 6, 0.35), (215, 8, 0.25)]:
        b, a = iirpeak(f0, q, fs=FS)
        out += g * lfilter(b, a, y)
    return out


def render(notes):
    total = max(s + d for s, d, _, _ in notes) + RELEASE + 1.0
    out = np.zeros(int(total * FS))
    # 同一时刻的和弦音，按音高从低到高错开
    notes = sorted(notes, key=lambda n: (round(n[0], 3), n[2]))
    last_onset, k = None, 0
    for s, d, n, v in notes:
        k = k + 1 if last_onset is not None and abs(s - last_onset) < 0.005 else 0
        last_onset = s
        start = s + k * STAGGER
        length = d + RELEASE
        y = pluck(midi(n), dur=length, pick_pos=0.15, seed=n * 7 + int(s * 100))
        env = np.ones(len(y))
        i0 = int(d * FS)
        env[i0:] = np.linspace(1, 0, len(y) - i0) ** 2     # 音符结束后淡出
        y = y * env * (v / 127)
        i = int(start * FS)
        out[i : i + len(y)] += y[: len(out) - i]
    out = add_body_resonance(out)
    return out / np.max(np.abs(out)) * 0.9


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("midi_in")
    ap.add_argument("wav_out")
    ap.add_argument("--speed", type=float, default=1.0, help=">1 更快, <1 更慢")
    args = ap.parse_args()

    notes = read_notes(args.midi_in, args.speed)
    audio = render(notes)
    wavfile.write(args.wav_out, FS, (audio * 32767).astype(np.int16))
    print(f"{len(notes)} 个音符 → {args.wav_out} ({len(audio) / FS:.1f} 秒)")
