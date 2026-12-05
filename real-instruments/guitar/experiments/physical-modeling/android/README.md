# 吉他物理建模 · 独立 APK

把 `../web/guitar_synth.html`（单文件演奏器）装进一个最小 WebView 壳，并临时附带
POP909 曲库用于本地试听。**页面源文件不改**，曲库只在打包时进 `build/assets`。

## 产物

- `../dist/吉他物理建模-0.1.0.apk`（约 12 MB）
- 包名 `com.keke.guitarsynth`，minSdk 26 / targetSdk 35
- 用 `C:/Users/keke/.android/debug.keystore` 签名（debug，SHA-256 `3bc6ee…e30e`），可直接覆盖安装后续 debug 包

## 构建

```bash
./build.sh                    # 用 VERSION 文件里的版本（带 POP909 曲库）
VERSION=0.1.1 ./build.sh      # 指定版本，成功后写回 VERSION
NO_SONGS=1 ./build.sh         # 只出合成器，不带曲库
SONGS_SRC=D:/other/POP909 ./build.sh
```

**每次打包必须递增版本号，旧包保留不覆盖**，详见 [`../打包规则.md`](../打包规则.md)。
同名包已存在时 `build.sh` 会直接报错退出；`versionCode` 由版本号自动计算（`主×10000+次×100+修`）。

依赖：系统 `python3`、JDK 17、Android SDK build-tools 36.1.0 + platform android-35。
流程是 `aapt2 → javac → d8 → zipalign → apksigner`，不经过 Gradle，也不需要联网。

## 壳怎么工作

- `MainActivity` 把 `assets/www` 通过 `https://app.local/` 暴露出去（`shouldInterceptRequest`），
  所以页面里的 `fetch()` 能正常读 `songs/index.json` 和 `songs/*.mid`，不会被 `file://` 的同源策略拦掉。
- 构建时在 `</body>` 前注入 `<script src="pkg.js">`，`pkg.js`（`web_extra/`）自己创建「④ 曲库」面板，
  挂在「播放 MIDI」那一节后面：搜索（歌名/歌手/编号）、调性筛选、速度筛选、排序、上一首/下一首/随机。
  它复用页面已有的 `parseMidi()` / `setSong()`。

## 曲库（临时，不入库）

- 来源 `F:/Test/_datasets/POP909`，只取每首的主 MIDI（不含 `versions/`），909 首约 10.8 MB。
- 打包时从 `key_audio.txt` 取调性、从 `beat_midi.txt` 的中位拍间隔算 BPM，写进 `songs/index.json`。
- 这些文件只存在于 `build/assets/www/songs/`，已被 `.gitignore` 排除；**不要提交**。
- POP909 的 MIT 只覆盖 MIDI 与标注，不覆盖词曲版权：本地试听可以，别随包分发。

## 已验证 / 未验证

- 已在模拟器（Android 16 / API 36，1080×2400）实装跑过：曲库 909 首、中文搜索（"晴天"→#516）、
  调性/速度筛选、载入、播放（`dumpsys media.audio_flinger` 有活跃音轨），返回键先收键盘、不误退出。
- 页面用了 `WebView.setWebContentsDebuggingEnabled(true)`，方便 `chrome://inspect` 或 CDP 调试；
  真要对外分发时把它删掉。
- 未验证：各家真机的触控延迟与扬声器表现（模拟器只证明了链路通）。
