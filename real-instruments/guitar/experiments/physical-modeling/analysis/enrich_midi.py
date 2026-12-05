#!/usr/bin/env python3
"""用同一首曲子的音频，给转写出来的 MIDI 补上它缺的力度（正式版；原型见 _temp/补丁/enrich_midi.py）。

为什么需要：常见转录模型导出的 MIDI 力度全是 100（《天空之外（扫弦）》848 个音全是 100），
所以每次扫弦一样响，扫弦的节奏感就没了。这里按"每次扫弦的峰值响度"给整组音一个力度。

不做：
  - 扫弦方向：干净合成音频上快速连续扫弦时，方向估计与随机无异（文档第 8 章）
  - 每根弦单独的力度：各弦混在一起，只能给整次扫弦一个力度

用法
  python enrich_midi.py 音频 输入.mid 输出.mid [--gain 1.0] [--only 1] [--ghost] [--force]
  --gain   力度映射的强弱（dB 偏差乘这个系数再排序映射），默认 1.0
  --only   只改这些轨（0 起，逗号分隔）。默认自动选：音色是吉他的轨，找不到就所有非鼓轨
  --ghost  把音频里有、MIDI 里没有的起音写成第 10 通道的轻"嗒"（默认关，只作试听）
  --force  起音对齐率低于 80% 也继续（默认直接退出，避免悄悄错位）

依赖: numpy scipy mido librosa（读 mp3/mp4 还需要系统里的 ffmpeg）
注意: 力度来自同一段音频，拿它和该音频比"像不像"是同源的——只能当功能自检，不能当"更好听"的证据。
"""
import argparse
import sys

import librosa
import mido
import numpy as np
from scipy.signal import fftconvolve

SR = 22050
GUITAR_PROGS = set(range(24, 32))          # GM 25–32，0 起：吉他族


def tempo_map(mid):
    """(tick, tempo) 升序；同一 tick 只留最后一个（重复的 set_tempo 很常见）"""
    best = {}
    for tr in mid.tracks:
        tick = 0
        for msg in tr:
            tick += msg.time
            if msg.type == "set_tempo":
                best[tick] = msg.tempo
    return sorted(best.items()) or [(0, 500000)]


def sec_at(tm, tpb, k):
    t, lk, q = 0.0, 0, 500000
    for tk, tv in tm:
        if tk >= k:                        # 事件从它所在 tick 起生效
            break
        t += (tk - lk) * q / 1e6 / tpb
        lk, q = tk, tv
    return t + (k - lk) * q / 1e6 / tpb


def tick_at(tm, tpb, sec):
    lo, hi = 0, 10 ** 7
    while lo < hi:
        mi = (lo + hi) // 2
        if sec_at(tm, tpb, mi) < sec:
            lo = mi + 1
        else:
            hi = mi
    return lo


def guitar_tracks(mid):
    hits = []
    for i, tr in enumerate(mid.tracks):
        prog = None
        name = ""
        for msg in tr:
            if msg.type == "program_change" and prog is None:
                prog = msg.program
            elif msg.type == "track_name" and not name:
                name = msg.name or ""
        if (prog is not None and prog in GUITAR_PROGS) or "guitar" in name.lower() or "吉他" in name:
            hits.append(i)
    if hits:
        return hits
    return [i for i, tr in enumerate(mid.tracks) if any(m.type == "note_on" and m.channel != 9 for m in tr)]


def main():
    ap = argparse.ArgumentParser(description="用音频给 MIDI 补力度")
    ap.add_argument("audio")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--gain", type=float, default=1.0)
    ap.add_argument("--only", default=None, help="要改的轨号，逗号分隔；默认自动选吉他轨")
    ap.add_argument("--ghost", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    y, _ = librosa.load(a.audio, sr=SR, mono=True)
    mid = mido.MidiFile(a.src)
    tm, tpb = tempo_map(mid), mid.ticks_per_beat
    keep = {int(x) for x in a.only.split(",")} if a.only else set(guitar_tracks(mid))
    print("要改的轨:", sorted(keep) or "（无）")

    # ---- 起音组：30 ms 链式分组，一次扫弦＝一组 ----
    ev = []
    for ti, tr in enumerate(mid.tracks):
        tick = 0
        for mi, msg in enumerate(tr):
            tick += msg.time
            if msg.type == "note_on" and msg.velocity > 0 and msg.channel != 9:
                ev.append((sec_at(tm, tpb, tick), ti, mi, msg))
    if not ev:
        sys.exit("输入 MIDI 里没有 note_on")
    ev.sort(key=lambda x: x[0])
    groups, cur = [], [ev[0]]
    for e in ev[1:]:
        if e[0] - cur[-1][0] < 0.03:
            cur.append(e)
        else:
            groups.append(cur)
            cur = [e]
    groups.append(cur)
    gt = np.array([g[0][0] for g in groups])

    # ---- 音频起音 + 整体偏移（10 ms 栅格互相关，再用中位残差微调）----
    env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=128)
    on = librosa.onset.onset_detect(onset_envelope=env, sr=SR, hop_length=128, units="time", delta=0.04)
    dt = 0.01
    T = int((max(gt.max(), on.max() if len(on) else 0) + 3) / dt)
    A = np.zeros(T); B = np.zeros(T)
    A[(gt / dt).astype(int)] = 1
    B[(np.asarray(on) / dt).astype(int)] = 1
    cc = fftconvolve(B, np.convolve(A, np.ones(3), "same")[::-1], mode="full")
    lag = (int(np.argmax(cc)) - (T - 1)) * dt
    res = np.array([on[np.argmin(np.abs(on - (q + lag)))] - (q + lag) for q in gt])
    good = res[np.abs(res) < 0.06]
    if len(good):
        lag += float(np.median(good))
    hit = int(np.sum(np.abs(res) < 0.06))
    print(f"音频相对 MIDI 偏移 {lag*1000:+.0f} ms（负=音频更早）；对得上的起音组 {hit}/{len(gt)}（{100*hit/len(gt):.0f}%）")
    if abs(lag) > 2.0:
        print("！偏移超过 2 秒，八成是锁错了（前奏静音/长段独奏），请先裁剪音频")
    if hit < 0.8 * len(gt) and not a.force:
        sys.exit("✗ 对齐率不到 80%，不写文件（确认没问题可加 --force）")

    # ---- 力度：起音后 80 ms 峰值响度，相对中位数 ----
    h = max(1, int(0.004 * SR))
    e = np.sqrt(np.convolve(y ** 2, np.ones(h) / h, "same"))
    db = []
    for t in gt:
        i0, i1 = int((t + lag) * SR), int((t + lag + 0.08) * SR)
        db.append(20 * np.log10(e[i0:i1].max() + 1e-9) if 0 <= i0 < i1 <= len(e) else np.nan)
    db = np.array(db)
    dev = db - np.nanmedian(db)
    dev[np.isnan(dev)] = 0.0
    dev *= a.gain
    # 分位映射，中位数锚在 100：不能让最响的一批顶在 127（原型里 32% 顶格，动态全削平）
    #   5% 分位 → 62，中位 → 100，95% 分位 → 120，两端各按自己的跨度线性拉伸
    lo, p50, hi = np.percentile(dev, [5, 50, 95])
    rel = (dev - p50) / max(hi - p50, 1e-6) if hi > p50 else np.zeros_like(dev)
    dn = (dev - p50) / max(p50 - lo, 1e-6) if p50 > lo else np.zeros_like(dev)
    vel = np.where(rel > 0, 100 + 20 * np.clip(rel, 0, 1), 100 - 38 * np.clip(-dn, 0, 1))
    vel = np.round(np.clip(vel, 30, 127)).astype(int)

    n = 0
    for g, v in zip(groups, vel):
        for _, ti, mi, msg in g:
            if ti in keep:
                mid.tracks[ti][mi].velocity = int(v)
                n += 1
    print(f"力度：偏差标准差 {np.std(dev):.1f} dB → P10/P50/P90 = {np.percentile(vel,[10,50,90]).astype(int).tolist()}"
          f"，改了 {n} 个音（顶到 127 的 {int(np.sum(vel>=127))} 个）")

    # ---- 鬼音：音频里有、MIDI 里没有的起音（默认关）----
    if a.ghost and len(on):
        un = [tt for tt in on if np.min(np.abs(gt + lag - tt)) > 0.06]
        strength = np.array([env[min(int(tt * SR / 128), len(env) - 1)] for tt in un]) if un else np.array([])
        if len(un):
            thr = np.percentile(strength, 25)
            picked = [(tt, s) for tt, s in zip(un, strength) if s >= thr]
            tr = mido.MidiTrack()
            tr.append(mido.MetaMessage("track_name", name="ghost strokes", time=0))
            prev = 0
            top = float(np.max(strength)) or 1.0
            for tt, s in sorted(picked):
                tk = tick_at(tm, tpb, max(0.0, tt - lag))
                tr.append(mido.Message("note_on", channel=9, note=42,
                                       velocity=int(np.clip(35 + 25 * s / top, 30, 70)), time=max(0, tk - prev)))
                tr.append(mido.Message("note_off", channel=9, note=42, velocity=0, time=10))
                prev = tk + 10
            mid.tracks.append(tr)
            print(f"鬼音：无对应的起音 {len(un)} 个，保留较强的 {len(picked)} 个（第 10 通道，仅试听）")
    elif a.ghost:
        print("鬼音：音频里没检出起音，跳过")

    mid.save(a.dst)
    print("→", a.dst)


if __name__ == "__main__":
    main()
