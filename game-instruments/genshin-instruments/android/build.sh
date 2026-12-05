#!/usr/bin/env bash
# 纯手工打包（不依赖 Gradle/AGP）：aapt2 → javac → d8 → zipalign → apksigner
set -euo pipefail
cd "$(dirname "$0")"

SDK="C:/Users/keke/AppData/Local/Android/Sdk"
BT="$SDK/build-tools/36.1.0"
AJAR="$SDK/platforms/android-35/android.jar"
PKG="com.keke.genshininst"
OUT="build"
DIST="../dist"
APK_NAME="genshin-instruments.apk"

rm -rf "$OUT"
mkdir -p "$OUT/assets/www" "$DIST" "$OUT/classes" "$OUT/dex" "$OUT/gen"

echo "[1/6] 复制网页资源 → assets/www"
(cd ../web && tar cf - --exclude=_shots --exclude=serve.py --exclude='*.pyc' .) | (cd "$OUT/assets/www" && tar xf -)
echo "      $(find "$OUT/assets/www" -type f | wc -l) 个文件, $(du -sh "$OUT/assets/www" | cut -f1)"

echo "[2/6] aapt2 compile 资源"
"$BT/aapt2.exe" compile --dir res -o "$OUT/res.zip"

echo "[3/6] aapt2 link"
"$BT/aapt2.exe" link \
  -o "$OUT/unaligned.apk" \
  -I "$AJAR" \
  --manifest AndroidManifest.xml \
  -R "$OUT/res.zip" \
  -A "$OUT/assets" \
  --java "$OUT/gen" \
  --min-sdk-version 21 \
  --target-sdk-version 34 \
  --version-code 1 --version-name 1.0 \
  --auto-add-overlay

echo "[4/6] javac"
find src "$OUT/gen" -name '*.java' > "$OUT/sources.txt"
javac -source 8 -target 8 -nowarn -encoding UTF-8 \
  -bootclasspath "$AJAR" -classpath "$AJAR" \
  -d "$OUT/classes" @"$OUT/sources.txt" > "$OUT/javac.log" 2>&1 || {
    echo "javac 失败："; iconv -f GBK -t UTF-8 "$OUT/javac.log" 2>/dev/null | tail -15 || tail -15 "$OUT/javac.log"; exit 1; }
test -f "$OUT/classes/${PKG//.//}/MainActivity.class"

echo "[5/6] d8 → classes.dex"
find "$OUT/classes" -name '*.class' > "$OUT/classes.txt"
java -cp "$BT/lib/d8.jar" com.android.tools.r8.D8 \
  --lib "$AJAR" --min-api 21 --release \
  --output "$OUT/dex" @"$OUT/classes.txt"

python - "$OUT" <<'PY'
import sys, zipfile, os, shutil
out = sys.argv[1]
src = os.path.join(out, "unaligned.apk")
dst = os.path.join(out, "withdex.apk")
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
    for it in zin.infolist():
        zout.writestr(it, zin.read(it.filename), it.compress_type)
    zout.write(os.path.join(out, "dex", "classes.dex"), "classes.dex",
               compress_type=zipfile.ZIP_DEFLATED)
print("     classes.dex 已并入")
PY

echo "[6/6] 对齐 + 签名"
KT=""
for c in "$(cygpath -u "${JAVA_HOME:-}" 2>/dev/null)/bin/keytool" "$(dirname "$(command -v java)")/keytool" "$SDK/../jbr/bin/keytool"; do
  [ -x "$c" ] && KT="$c" && break
done
[ -z "$KT" ] && KT=keytool
echo "     keytool: $KT"
KS="debug.keystore"   # 放在工程根，避免每次清理 build 就换签名
if [ ! -f "$KS" ]; then
  "$KT" -genkeypair -keystore "$KS" -storepass android -keypass android \
    -alias androiddebugkey -dname "CN=Android Debug,O=Android,C=US" \
    -keyalg RSA -keysize 2048 -validity 10000 >/dev/null 2>&1
fi
"$BT/zipalign.exe" -f -p 4 "$OUT/withdex.apk" "$OUT/aligned.apk"
java -jar "$BT/lib/apksigner.jar" sign \
  --ks "$KS" --ks-pass pass:android --key-pass pass:android \
  --ks-key-alias androiddebugkey \
  --out "$DIST/$APK_NAME" "$OUT/aligned.apk"
java -jar "$BT/lib/apksigner.jar" verify "$DIST/$APK_NAME"

echo
echo "产物: $(cd "$DIST" && pwd)/$APK_NAME  ($(du -h "$DIST/$APK_NAME" | cut -f1))"
