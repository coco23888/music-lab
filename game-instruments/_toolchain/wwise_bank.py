# -*- coding: utf-8 -*-
"""
Wwise bank reader for 《洛克王国：世界》 bank v135 (Wwise 2021.1).

Resolves a Wwise event name to the .wem audio ids that event plays.

Why not reuse tools/rocom-petvo-master/scripts/wwise.py:
  that parser hardcodes directParentID at Sound@25 / container@11, which only
  holds for pet-voice banks. Music banks are full of MusicSegment /
  MusicPlaylist / MusicTrack objects whose bodies have different prefix sizes,
  so the pet parser either misses them or walks the wrong links.

Layout measured on Music.bnk / Music_Pet_Sing.bnk (see 音乐/_arch.py):
  Event        action list, uint8 count, action ids from +5, stride 4
  Action       target id at +6
  MusicPlaylist / MusicSwitch / MusicSegment
               directParentID at +12, playlist/segment child ids as plain u32s
               in the body (verified: web_01 playlist -> segments at +39/+172)
  MusicSegment MusicTrack child ids as plain u32s in the body
  MusicTrack   sourceID (the .wem id) at +14  [1040/1052 tracks agree]
  Sound        sourceID at +9

Audio bytes live either embedded (DIDX/DATA in the same bank) or as loose
<id>.wem files beside the banks. Both are handled.
"""
from __future__ import annotations

import struct
from pathlib import Path

# HIRC object types
SETTINGS, SOUND, ACTION, EVENT = 1, 2, 3, 4
RAN_SEQ, SWITCH, ACTOR_MIXER = 5, 6, 7
BUS, LAYER_CONTAINER = 8, 9
MUSIC_SEGMENT, MUSIC_TRACK, MUSIC_SWITCH, MUSIC_PLAYLIST = 10, 11, 12, 13

# object types whose body carries child ids we want to follow
PARENT_OFF = {MUSIC_PLAYLIST: 12, MUSIC_SWITCH: 12, MUSIC_SEGMENT: 12, SOUND: 9}
SOURCE_OFF = {MUSIC_TRACK: 14, SOUND: 9}


def fnv1_32(name: str) -> int:
    """Wwise FNV-1 (not 1a), name lowercased first."""
    h = 2166136261
    for b in name.lower().encode():
        h = ((h * 16777619) & 0xFFFFFFFF) ^ b
    return h


class Bank:
    """Lazily-parsed Wwise SoundBank."""

    _cache: dict[str, "Bank"] = {}

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.buf = self.path.read_bytes()
        self.objs: dict[int, tuple[int, int, int]] = {}
        self.didx: dict[int, tuple[int, int]] = {}
        self.data_off: int | None = None
        self.version: int | None = None
        self._parse()

    @classmethod
    def get(cls, path: Path | str) -> "Bank":
        key = str(Path(path).resolve()).lower()
        if key not in cls._cache:
            cls._cache[key] = Bank(path)
        return cls._cache[key]

    def _parse(self) -> None:
        b, p = self.buf, 0
        n = len(b)
        while p + 8 <= n:
            tag = b[p:p + 4]
            sz = struct.unpack_from("<I", b, p + 4)[0]
            off = p + 8
            if tag == b"BKHD":
                self.version = struct.unpack_from("<I", b, off)[0]
            elif tag == b"DIDX":
                for i in range(sz // 12):
                    wid, o, s = struct.unpack_from("<III", b, off + i * 12)
                    self.didx[wid] = (o, s)
            elif tag == b"DATA":
                self.data_off = off
            elif tag == b"HIRC":
                cnt = struct.unpack_from("<I", b, off)[0]
                q = off + 4
                for _ in range(cnt):
                    if q + 5 > n:
                        break
                    typ = b[q]
                    osz = struct.unpack_from("<I", b, q + 1)[0]
                    oid = struct.unpack_from("<I", b, q + 5)[0]
                    self.objs[oid] = (typ, q + 5, q + 5 + osz)
                    q += 5 + osz
            p = off + sz
            if sz == 0:
                break

    def type_of(self, oid: int):
        o = self.objs.get(oid)
        return o[0] if o else None

    def body(self, oid: int) -> bytes:
        _, s, e = self.objs[oid]
        return self.buf[s:e]

    def _u32_at(self, oid: int, off: int):
        _, s, e = self.objs[oid]
        if s + off + 4 > e:
            return None
        return struct.unpack_from("<I", self.buf, s + off)[0]

    # ---------------------------------------------------------------- events
    def event_roots(self, event_name: str) -> list[int]:
        return self.event_roots_by_id(fnv1_32(event_name))

    def event_names(self) -> list[int]:
        return [o for o, (t, _, _) in self.objs.items() if t == EVENT]

    def event_roots_by_id(self, eid: int) -> list[int]:
        if self.type_of(eid) != EVENT:
            return []
        _, s, _ = self.objs[eid]
        cnt = self.buf[s + 4]
        roots = []
        for k in range(cnt):
            aid = struct.unpack_from("<I", self.buf, s + 5 + 4 * k)[0]
            if self.type_of(aid) == ACTION:
                t = self._u32_at(aid, 6)
                if t is not None and t in self.objs:
                    roots.append(t)
        return roots

    def has_event(self, event_name: str) -> bool:
        return self.type_of(fnv1_32(event_name)) == EVENT

    # ------------------------------------------------------- children of a node
    # Which child object types each parent may legitimately own. Restricting the
    # type is essential: a body also contains *data* u32s (state ids, fades,
    # clip ids) that can collide with unrelated object ids elsewhere in the
    # bank, and following those drags in hundreds of unrelated tracks.
    #
    # ACTOR_MIXER 故意不在任何父节点的允许子类型里：它是整个 bank 共用的父混音器，
    # 每个容器 body 里都存着它的 id，跟着走会把 bank 里所有 Sound 都捞进来
    # （Interactive_Toy_Instrument.bnk：37 个事件全被解析成同一组 49 个 wem）。
    # 2026-11-29 在 MusicResearch 侧修掉；quickbms/音乐 那份是旧版。
    CHILD_TYPES = {
        MUSIC_PLAYLIST: {MUSIC_SEGMENT, MUSIC_PLAYLIST, MUSIC_TRACK},
        MUSIC_SWITCH: {MUSIC_PLAYLIST, MUSIC_SEGMENT, MUSIC_TRACK},
        MUSIC_SEGMENT: {MUSIC_TRACK},
        RAN_SEQ: {SOUND, RAN_SEQ, SWITCH, LAYER_CONTAINER},
        SWITCH: {SOUND, RAN_SEQ, SWITCH, LAYER_CONTAINER},
        LAYER_CONTAINER: {SOUND, RAN_SEQ, SWITCH, LAYER_CONTAINER},
    }

    def child_ids(self, oid: int, valid: set[int]) -> list[int]:
        """Child object ids of the allowed types referenced in this node's body."""
        typ = self.type_of(oid)
        allowed = self.CHILD_TYPES.get(typ)
        if not allowed:
            return []
        out = []
        _, s, e = self.objs[oid]
        body = self.buf[s:e]
        for k in range(0, len(body) - 3):
            v = struct.unpack_from("<I", body, k)[0]
            if v == oid or v not in valid:
                continue
            if self.type_of(v) in allowed:
                out.append(v)
        return list(dict.fromkeys(out))

    def source_id(self, oid: int):
        off = SOURCE_OFF.get(self.type_of(oid))
        if off is None:
            return None
        return self._u32_at(oid, off)

    # -------------------------------------------------------------- traversal
    def walk_wems(self, root: int, wem_ok=None, max_depth: int = 12) -> list[int]:
        """Depth-first walk from a root node collecting audio ids.

        `wem_ok(id)` decides whether a candidate id is really an audio source,
        which keeps us from mistaking a nested bank object for a .wem.
        """
        out: list[int] = []
        seen: set[int] = set()

        def rec(oid: int, depth: int):
            if oid in seen or depth > max_depth or oid not in self.objs:
                return
            seen.add(oid)
            typ = self.type_of(oid)
            if typ in SOURCE_OFF:
                sid = self.source_id(oid)
                if sid and (wem_ok is None or wem_ok(sid)):
                    out.append(sid)
            for c in sorted(self.child_ids(oid, set(self.objs))):
                rec(c, depth + 1)

        rec(root, 0)
        return list(dict.fromkeys(out))

    def read_media(self, wem_id: int):
        """Extract embedded audio bytes for wem_id, or None if external."""
        if wem_id not in self.didx or self.data_off is None:
            return None
        o, s = self.didx[wem_id]
        start = self.data_off + o
        return self.buf[start:start + s]

    def all_source_ids(self) -> list[int]:
        return [self.source_id(o) for o in self.objs
                if self.type_of(o) in SOURCE_OFF and self.source_id(o)]
