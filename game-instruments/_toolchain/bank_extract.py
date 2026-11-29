# -*- coding: utf-8 -*-
"""读 .bnk：对象概览、Event → wem 链路、RanSeq 分组，并把音频导成 .wem。

这里只做**音乐侧**的读法（MusicSegment / MusicTrack / RanSeq / Switch）。
精灵叫声那套（Sound 直连、按宠物名拼事件）不在本项目范围。

两种 bank 的差别（都实测过）
--------------------------
* 器乐 bank（`Interactive_Furniture` / `Music_WeilianOrgan` / `Interactive_S5_WanJu`）
  事件能一路走到 wem，用 `--events`。
* 玩具乐器 bank（`Interactive_Toy_Instrument`，手碟就在里面）
  Event → Switch 的 body 里只有它自己的父混音器 id，没有静态子节点 id——
  子节点由游戏内 switch 参数选，bank 里查不出静态映射。所以这个 bank 只认
  `--groups`：9 组 RanSeq × 4 个敲击变体 = 36 个 wem，和 `ROLEPLAY_MUSIC_CONF`
  的 9 个音符一一对应（手工对齐过一次，见 roco-handpan/data/s4_bank_wems.json）。

用法
----
  py bank_extract.py                                   # 概览（默认手碟 bank）
  py bank_extract.py --bank Music_WeilianOrgan.bnk --events
  py bank_extract.py --groups --json out/groups.json
  py bank_extract.py --dump-wem out/wem                # 内嵌的抠出来，散装的抄过来
  py bank_extract.py --hash Handpan_01 手碟_01          # 事件名 → FNV-1 哈希，看命中没
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paths
from wwise_bank import (
    ACTION, ACTOR_MIXER, EVENT, LAYER_CONTAINER, MUSIC_PLAYLIST, MUSIC_SEGMENT,
    MUSIC_SWITCH, MUSIC_TRACK, RAN_SEQ, SOUND, SWITCH, Bank, fnv1_32,
)

TYPE_NAME = {
    SOUND: "Sound", ACTION: "Action", EVENT: "Event", RAN_SEQ: "RanSeq",
    SWITCH: "Switch", ACTOR_MIXER: "ActorMixer", LAYER_CONTAINER: "Layer",
    MUSIC_SEGMENT: "MusicSegment", MUSIC_TRACK: "MusicTrack",
    MUSIC_SWITCH: "MusicSwitch", MUSIC_PLAYLIST: "MusicPlaylist",
}


def tname(bank: Bank, oid: int) -> str:
    t = bank.type_of(oid)
    return TYPE_NAME.get(t, f"type{t}")


def event_rows(bank: Bank) -> list[dict]:
    """每个 Event 一条：根节点、可达 wem。走不通时 wems 为空。"""
    rows = []
    for eid, (typ, _, _) in sorted(bank.objs.items()):
        if typ != EVENT:
            continue
        roots = bank.event_roots_by_id(eid)
        wems: list[int] = []
        for r in roots:
            wems += bank.walk_wems(r)
        rows.append({
            "event_id": eid,
            "roots": [{"id": r, "type": tname(bank, r)} for r in roots],
            "wems": sorted(set(wems)),
        })
    return rows


def ranseq_groups(bank: Bank) -> tuple[list[dict], list[int]]:
    """RanSeq → 它的 Sound 们。返回 (组列表, 组外的单 Sound 的 wem)。"""
    groups, in_group = [], set()
    for oid, (typ, _, _) in bank.objs.items():
        if typ != RAN_SEQ:
            continue
        kids = [k for k in bank.child_ids(oid, set(bank.objs)) if bank.type_of(k) == SOUND]
        wems = [bank.source_id(k) for k in kids if bank.source_id(k)]
        in_group.update(wems)
        groups.append({"ranseq": oid, "wems": wems})
    groups.sort(key=lambda g: min(g["wems"]) if g["wems"] else 0)
    singles = [bank.source_id(o) for o, (t, _, _) in bank.objs.items()
               if t == SOUND and bank.source_id(o) and bank.source_id(o) not in in_group]
    return groups, sorted(singles)


def dump_wems(bank: Bank, dest: Path) -> tuple[int, int]:
    """内嵌的从 DIDX/DATA 抠；散装的（bank 旁边 <id>.wem）直接抄。返回 (内嵌, 散装)。"""
    dest.mkdir(parents=True, exist_ok=True)
    ids = set(bank.didx) | {bank.source_id(o) for o, (t, _, _) in bank.objs.items()
                            if t == SOUND and bank.source_id(o)}
    embedded = loose = 0
    for wid in sorted(ids):
        data = bank.read_media(wid)
        if data:
            embedded += 1
        else:
            side = bank.path.parent / f"{wid}.wem"
            if not side.exists():
                continue
            data = side.read_bytes()
            loose += 1
        (dest / f"{wid}.wem").write_bytes(data)
    return embedded, loose


def main() -> int:
    ap = argparse.ArgumentParser(description="bnk → 概览 / 事件 / RanSeq 组 / wem")
    ap.add_argument("--bank", type=Path, help="bank 文件；默认取 paths.bank_path()")
    ap.add_argument("--events", action="store_true", help="打印 Event → wem")
    ap.add_argument("--groups", action="store_true", help="打印 RanSeq 分组")
    ap.add_argument("--json", type=Path, help="把 --events / --groups 的结果写 json")
    ap.add_argument("--dump-wem", type=Path, metavar="DIR", help="导出 wem 到目录")
    ap.add_argument("--hash", nargs="*", default=[], help="算事件名哈希并看是否命中")
    args = ap.parse_args()

    bank_file = args.bank or paths.bank_path()
    if not bank_file.exists():
        print(f"找不到 bank：{bank_file}\n用 --bank 指定，或设 ROCO_EXPORT_ROOT 指向解包产物根",
              file=sys.stderr)
        return 2

    bank = Bank(bank_file)
    hist = Counter(t for t, _, _ in bank.objs.values())
    print(f"{bank_file.name}  v{bank.version}")
    print("  对象 " + "  ".join(f"{TYPE_NAME.get(t, t)}×{n}" for t, n in sorted(hist.items())))
    print(f"  内嵌 wem {len(bank.didx)} 个；散装 wem "
          f"{len(list(bank_file.parent.glob('*.wem')))} 个")

    if args.hash:
        event_ids = {o for o, (t, _, _) in bank.objs.items() if t == EVENT}
        for name in args.hash:
            h = fnv1_32(name)
            print(f"  {h:>12}  {'命中' if h in event_ids else '----'}  {name}")

    payload: dict = {}
    if args.events:
        rows = event_rows(bank)
        print(f"事件 {len(rows)} 个")
        dead = 0
        for row in rows:
            wems = ",".join(map(str, row["wems"])) or "-"
            dead += not row["wems"]
            print(f"  E{row['event_id']:>12}  {wems}")
        if dead:
            print(f"  其中 {dead} 个事件走不到 wem —— 这类 bank 请改用 --groups")
        payload["events"] = rows

    if args.groups:
        groups, singles = ranseq_groups(bank)
        print(f"RanSeq {len(groups)} 组，组外单 Sound {len(singles)} 个")
        for i, g in enumerate(groups, 1):
            print(f"  [{i:>2}] ranseq {g['ranseq']:>11}  {','.join(map(str, g['wems']))}")
        payload["groups"] = groups
        payload["singles"] = singles

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload or {"bank": bank_file.name},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写入 {args.json}")

    if args.dump_wem:
        emb, loose = dump_wems(bank, args.dump_wem)
        print(f"导出 {emb + loose} 个 wem 到 {args.dump_wem}（内嵌 {emb} / 散装 {loose}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
