# -*- coding: utf-8 -*-
"""判定逻辑的回归自检 —— 重点是 A2（和弦被算成旋律跳进）。

为什么要单独一份
----------------
`fit_check` 的判级结论会被 `文档/02`、`文档/06` 里的「这歌能不能弹」直接引用，
改一次跳进算法，所有历史结论都可能变。这里把几条会踩的边界钉死：
和弦内不算跳进、每条音线都要看、没时间信息时不能悄悄改变行为。

用法：py -3.13 tools/check_fit.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from fit_check import (  # noqa: E402
    MOMENT_BEAT, Ev, analyze, analyze_song, cluster_by_moment,
    max_leap, read_midi_events, split_by_gap,
)

FAIL: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'OK  ' if cond else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(label)


def clusters_of(pairs: list[tuple[float, int]]) -> list[list[int]]:
    return cluster_by_moment([Ev(t, m) for t, m in pairs], MOMENT_BEAT)


def leap_of(pairs: list[tuple[float, int]]) -> int:
    return max_leap(clusters_of(pairs))


def main() -> int:
    print("== A2：和弦内的纵向音程不算跳进 ==")
    # E3+C4 同时按下，接 G3+B3。旧算法把扁平序列当 E3→C4→G3→B3，得出 8
    pairs = [(0.0, 52), (0.0, 60), (1.0, 55), (1.0, 62)]
    check("E3+C4 → G3+B3 = 3 半音", leap_of(pairs) == 3, f"{leap_of(pairs)}")
    r = analyze([m for _, m in pairs], clusters_of(pairs))
    check("该片段判 A", r["grade"] == "A", f"{r['grade']} {r['label']}")
    check("和弦组数 = 2", r["chord_groups"] == 2, str(r["chord_groups"]))

    # 三和弦内部的三度叠置更不能算跳进
    triad = [(0.0, 52), (0.0, 57), (0.0, 60), (1.0, 55), (1.0, 59), (1.0, 62)]
    check("三和弦平移 = 3 半音", leap_of(triad) == 3, f"{leap_of(triad)}")

    print("\n== 真跳进不能被一起豁免掉 ==")
    check("A2 → E4（单音）= 19 半音", leap_of([(0.0, 45), (1.0, 64)]) == 19,
          f"{leap_of([(0.0, 45), (1.0, 64)])}")
    # 原调就在九音内、只是跳得远：不该判 C。跳进只有「折叠把音挪走」才是问题，
    # 原曲自己写的 12 度照抄就行。这条钉住设计意图，别被后来的改动悄悄翻掉。
    bass_ok = [(0.0, 45), (0.0, 60), (1.0, 57), (1.0, 60)]
    check("原调 A2→A3 大跳仍判 A", analyze([m for _, m in bass_ok],
                                      clusters_of(bass_ok))["grade"] == "A")

    # 低音线被折叠拉断、高音线没动 —— 旧算法只看得到高音线，漏判成 B。
    # 取自站点《星际穿越》第 5 段：F4+C5 同时按下，接 E5。
    broken = [(0.0, 65), (0.0, 72), (1.0, 76)]
    check("低音线 F3→E4 断裂 = 11", leap_of(broken) == 11, f"{leap_of(broken)}")
    r2 = analyze([m for _, m in broken], clusters_of(broken))
    check("低音线断裂判 C", r2["grade"] == "C", f"{r2['grade']} {r2['label']}")

    print("\n== 没有时间信息时退回旧行为 ==")
    check("无簇：E3+C4 仍如实报 8", analyze([52, 60])["max_leap"] == 8,
          str(analyze([52, 60])["max_leap"]))
    check("无簇：和弦组数为 0", analyze([52, 60])["chord_groups"] == 0)

    print("\n== 同刻判定的边界 ==")
    # 1/32 拍以内算同一次按下；明显晚一点就不算
    check("差 1/64 拍 → 同簇", len(clusters_of([(0.0, 52), (1 / 64, 60)])) == 1)
    check("差 1/8 拍 → 两簇", len(clusters_of([(0.0, 52), (1 / 8, 60)])) == 2)
    # 时间相同但音高重复（同一键敲两下）不该被并掉
    check("同刻同音仍算两个音", clusters_of([(0.0, 60), (0.0, 60)]) == [[60, 60]])

    print("\n== 整首链路（简谱 / 分段 / JSON 字段）==")
    from fit_check import parse_jianpu_lines
    segs = parse_jianpu_lines("1 2 3 | 4 5 6")
    check("简谱切成 2 段", len(segs) == 2, str(len(segs)))
    check("简谱事件带 None 时间", all(e.t is None for s in segs for e in s))
    song = analyze_song(segs, [], None)
    check("整首汇总有 playable_ratio", "playable_ratio" in song)
    check("每段都有 chord_groups", all("chord_groups" in x for x in song["segments"]))

    print("\n== 真实 MIDI（有缓存就跑）==")
    midi_dir = ROOT / "data" / "rocomusic" / "midi"
    manifest = ROOT / "data" / "rocomusic" / "midi_manifest.json"
    if midi_dir.exists() and manifest.exists():
        rows = [r for r in json.loads(manifest.read_text(encoding="utf-8")) if r["ok"]]
        errors, worse = 0, []
        for row in rows[:120]:
            path = midi_dir / f"{row['id']}.mid"
            if not path.exists():
                continue
            try:
                evs, _ = read_midi_events(path)
                segs = split_by_gap(evs, 1.5)
                analyze_song(segs, [], None)
                analyze_song(segs, [], MOMENT_BEAT)
            except Exception as exc:                     # noqa: BLE001
                errors += 1
                worse.append(f"{row['title']}: {exc}")
        check("120 首跑通两种模式", errors == 0, (worse[0] if worse else ""))
    else:
        print("  [SKIP] 没有站点 MIDI 缓存（抓取脚本已移除，需要时从 git 历史取）")

    print()
    if FAIL:
        print(f"失败 {len(FAIL)} 条：{FAIL}")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
