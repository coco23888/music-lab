# -*- coding: utf-8 -*-
"""PDMX genres → 稳定英文键 + 中文显示名。组合标签（classical-folk）拆成多个主类。"""
from __future__ import annotations

# 内部键 → 界面中文（用户只看中文）
GENRE_ZH: dict[str, str] = {
    "classical": "古典",
    "folk": "民谣",
    "soundtrack": "影视原声",
    "rock": "摇滚",
    "pop": "流行",
    "jazz": "爵士",
    "electronic": "电子",
    "religiousmusic": "宗教音乐",
    "worldmusic": "世界音乐",
    "hiphop": "嘻哈",
    "metal": "金属",
    "rbfunksoul": "节奏布鲁斯",
    "country": "乡村",
    "newage": "新世纪",
    "experimental": "实验",
    "other": "其他",
}

# 界面下拉顺序（「其他」放最后）
GENRE_ORDER = [
    "classical", "folk", "soundtrack", "pop", "rock", "jazz", "electronic",
    "religiousmusic", "worldmusic", "hiphop", "metal", "rbfunksoul",
    "country", "newage", "experimental", "other",
]


def parse_genres(raw) -> list[str]:
    """把 PDMX 的 genres 字段拆成内部键列表（去重、保序）。无 → []。"""
    if not raw:
        return []
    text = str(raw).strip().lower()
    if not text or text in ("na", "nan", "none"):
        return []
    keys: list[str] = []
    seen: set[str] = set()
    for part in text.replace("|", ",").replace(";", ",").replace("/", "-").split(","):
        for atom in part.strip().split("-"):
            a = atom.strip()
            if not a:
                continue
            key = a if a in GENRE_ZH and a != "other" else "other"
            if key not in seen:
                seen.add(key)
                keys.append(key)
    return keys


def zh_list(keys: list[str]) -> list[str]:
    return [GENRE_ZH[k] for k in keys if k in GENRE_ZH]


def zh_joined(keys: list[str]) -> str:
    return "、".join(zh_list(keys))
