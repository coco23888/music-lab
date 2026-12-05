#!/usr/bin/env bash
# 吉他物理建模合成器 · 独立 APK
# 纯手工打包（不依赖 Gradle/AGP）：aapt2 → javac → d8 → zipalign → apksigner
#
# 页面本体来自 ../web/guitar_synth.html，**原样复制、不改源文件**；
# 曲库（POP909）只在打包时临时进 assets，build/ 与 dist/ 都不入库。
#
# 版本与打包规则见 ../打包规则.md：每次打包必须递增版本号，同名旧包绝不覆盖。
#
# 用法：
#   ./build.sh                 # 用 VERSION 文件里的版本
#   VERSION=0.1.1 ./build.sh   # 指定版本，成功后写回 VERSION
#   SONGS_SRC=... ./build.sh   # 换一个 POP909 目录
#   NO_SONGS=1 ./build.sh      # 不带曲库，只出合成器
set -euo pipefail
cd "$(dirname "$0")"

SDK="${ANDROID_SDK:-C:/Users/keke/AppData/Local/Android/Sdk}"
BT="$SDK/build-tools/36.1.0"
AJAR="$SDK/platforms/android-35/android.jar"
PKG="com.keke.guitarsynth"

VER_FILE="VERSION"
VER_NAME="${VERSION:-$(cat "$VER_FILE" 2>/dev/null || echo 0.1.0)}"
VER_NAME="${VER_NAME#v}"
[[ "$VER_NAME" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "✗ 版本号格式不对：$VER_NAME（要 主.次.修）"; exit 1; }
IFS=. read -r V_MAJ V_MIN V_PAT <<< "$VER_NAME"
VER_CODE=$(( V_MAJ * 10000 + V_MIN * 100 + V_PAT ))

OUT="build"
DIST="../dist"
APK_NAME="吉他物理建模-${VER_NAME}.apk"
APK_PATH="$DIST/$APK_NAME"
SONGS_SRC="${SONGS_SRC:-F:/Test/_datasets/POP909}"

[ -x "$BT/aapt2.exe" ] || { echo "找不到 aapt2: $BT"; exit 1; }
[ -f "$AJAR" ] || { echo "找不到 android.jar: $AJAR"; exit 1; }

# 旧版本必须保留：同名包已存在就直接退出，绝不覆盖
if [ -e "$APK_PATH" ]; then
  echo "✗ $APK_NAME 已存在，旧包不覆盖。"
  echo "  先把版本抬一级再打：VERSION=x.y.z ./build.sh"
  exit 1
fi

python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$OUT"
mkdir -p "$OUT/assets/www/songs" "$OUT/classes" "$OUT/dex" "$OUT/gen" "$DIST"

echo "[1/7] 复制页面 + 注入曲库脚本"
python3 - "$OUT" "$SONGS_SRC" "${NO_SONGS:-0}" <<'PY'
import sys, os, shutil, pathlib
out, songs_src, no_songs = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
www = pathlib.Path(out) / "assets" / "www"
src = pathlib.Path("../web/guitar_synth.html")
html = src.read_text(encoding="utf-8")
marker = "</body>"
assert marker in html, "页面里找不到 </body>"
inject = '<script src="pkg.js"></script>\n'
html = html.replace(marker, inject + marker, 1)
(www / "index.html").write_text(html, encoding="utf-8")
shutil.copy2("web_extra/pkg.js", www / "pkg.js")
print(f"      index.html {len(html)/1024:.0f} KB  +  pkg.js")
PY

if [ "${NO_SONGS:-0}" != "1" ]; then
echo "[2/7] 临时打包曲库（只进 build/assets，不入库）"
python3 - "$OUT" "$SONGS_SRC" <<'PY'
import sys, os, json, shutil, statistics, pathlib
out, src = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
songs_dir = out / "assets" / "www" / "songs"
idx_file = src / "songs_cn.json"
if not idx_file.exists():
    print(f"     ! 找不到 {idx_file}，跳过曲库")
    sys.exit(0)
songs = json.loads(idx_file.read_text(encoding="utf-8"))

def avg_vel(path):
    """平均 note-on 力度（1–127），给曲库列表当"这曲有多响"用。手写扫描，不引第三方库。"""
    d = path.read_bytes()
    if len(d) < 14 or d[:4] != b"MThd":
        return 0
    i, tot, cnt = 14, 0, 0
    while i + 8 <= len(d) and d[i:i+4] == b"MTrk":
        ln = int.from_bytes(d[i+4:i+8], "big")
        j, end, st = i + 8, min(i + 8 + ln, len(d)), 0
        while j < end:
            while j < end and d[j] & 0x80:      # 跳过 delta-time（VLQ）
                j += 1
            j += 1
            if j >= end:
                break
            if d[j] & 0x80:
                st = d[j]; j += 1
            if st in (0xFF, 0xF0, 0xF7):        # meta / sysex：读 VLQ 长度再整体跳过
                if st == 0xFF:
                    j += 1
                l = 0
                while j < end:
                    c = d[j]; j += 1; l = (l << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                j += l
                continue
            hi = st & 0xF0
            if hi in (0xC0, 0xD0):              # 单字节数据的通道消息
                j += 1
            else:
                if hi == 0x90 and (st & 0x0F) != 9 and j + 1 < end and d[j+1] > 0:
                    tot += d[j+1]; cnt += 1
                j += 2
        i += 8 + ln
    return round(tot / cnt) if cnt else 0

items, total = [], 0
for s in songs:
    sid = s.get("id", "")
    mid = src / (s.get("midi") or f"{sid}/{sid}.mid")
    if not mid.exists():
        continue
    key = ""
    kf = src / sid / "key_audio.txt"
    if kf.exists():
        parts = kf.read_text(encoding="utf-8", errors="ignore").split()
        if len(parts) >= 3:
            key = parts[2]
    bpm, dur = 0, 0
    bf = src / sid / "beat_midi.txt"
    if bf.exists():
        ts = []
        for line in bf.read_text(encoding="utf-8", errors="ignore").splitlines():
            p = line.split()
            if len(p) >= 1:
                try: ts.append(float(p[0]))
                except ValueError: pass
        if len(ts) >= 2:
            dur = int(ts[-1])
            d = [b - a for a, b in zip(ts, ts[1:]) if 0.05 < b - a < 2.0]
            if d: bpm = int(round(60.0 / statistics.median(d)))
    name = f"{sid}.mid"
    shutil.copy2(mid, songs_dir / name)
    total += mid.stat().st_size
    items.append({"i": sid, "t": s.get("title", sid), "a": s.get("artist", ""), "k": key, "b": bpm, "d": dur, "v": avg_vel(mid), "f": name})
(songs_dir / "index.json").write_text(json.dumps(items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"     {len(items)} 首, MIDI {total/1048576:.1f} MB, 索引 {(songs_dir/'index.json').stat().st_size/1024:.0f} KB")
PY
else
echo "[2/7] NO_SONGS=1，跳过曲库"
fi

echo "[3/7] aapt2 compile"
"$BT/aapt2.exe" compile --dir res -o "$OUT/res.zip"

echo "[4/7] aapt2 link"
"$BT/aapt2.exe" link \
  -o "$OUT/unaligned.apk" \
  -I "$AJAR" \
  --manifest AndroidManifest.xml \
  -R "$OUT/res.zip" \
  -A "$OUT/assets" \
  --java "$OUT/gen" \
  --min-sdk-version 26 \
  --target-sdk-version 35 \
  --version-code "$VER_CODE" --version-name "$VER_NAME" \
  --auto-add-overlay

echo "[5/7] javac + d8"
find src "$OUT/gen" -name '*.java' > "$OUT/sources.txt"
javac --release 8 -nowarn -encoding UTF-8 \
  -classpath "$AJAR" -d "$OUT/classes" @"$OUT/sources.txt"
test -f "$OUT/classes/${PKG//.//}/MainActivity.class"
find "$OUT/classes" -name '*.class' > "$OUT/classes.txt"
java -cp "$BT/lib/d8.jar" com.android.tools.r8.D8 \
  --lib "$AJAR" --min-api 26 --release \
  --output "$OUT/dex" @"$OUT/classes.txt"

python3 - "$OUT" <<'PY'
import sys, zipfile, os
out = sys.argv[1]
src, dst, dex = os.path.join(out, "unaligned.apk"), os.path.join(out, "withdex.apk"), os.path.join(out, "dex", "classes.dex")
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
    for it in zin.infolist():
        zout.writestr(it, zin.read(it.filename), it.compress_type)
    zout.write(dex, "classes.dex", compress_type=zipfile.ZIP_DEFLATED)
PY

echo "[6/7] 对齐"
"$BT/zipalign.exe" -f -p 4 "$OUT/withdex.apk" "$OUT/aligned.apk"

echo "[7/7] 签名"
KT=""
for c in "$(dirname "$(command -v java)")/keytool" "$SDK/../jbr/bin/keytool"; do
  [ -x "$c" ] && KT="$c" && break
done
[ -z "$KT" ] && KT=keytool
KS="${KS_FILE:-C:/Users/keke/.android/debug.keystore}"
if [ ! -f "$KS" ]; then
  KS="debug.keystore"
  if [ ! -f "$KS" ]; then
    "$KT" -genkeypair -keystore "$KS" -storepass android -keypass android \
      -alias androiddebugkey -dname "CN=Android Debug,O=Android,C=US" \
      -keyalg RSA -keysize 2048 -validity 10000 >/dev/null 2>&1
  fi
fi
java -jar "$BT/lib/apksigner.jar" sign \
  --ks "$KS" --ks-pass pass:android --key-pass pass:android \
  --ks-key-alias androiddebugkey \
  --out "$DIST/$APK_NAME" "$OUT/aligned.apk"
java -jar "$BT/lib/apksigner.jar" verify "$DIST/$APK_NAME"

echo
echo "APK: $(cd "$DIST" && pwd)/$APK_NAME  ($(du -h "$DIST/$APK_NAME" | cut -f1))  versionCode $VER_CODE"
if [ "$VER_NAME" != "$(cat "$VER_FILE" 2>/dev/null || true)" ]; then
  printf '%s\n' "$VER_NAME" > "$VER_FILE"
  echo "VERSION -> $VER_NAME"
fi
