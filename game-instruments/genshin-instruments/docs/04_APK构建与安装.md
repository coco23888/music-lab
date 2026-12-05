# APK 构建与安装

## 装到手机

`dist/genshin-instruments.apk`，12 MB。

- minSdk **21**（Android 5.0 起），targetSdk 34
- 锁 **sensorLandscape**（横屏，可左右翻转，不会转竖屏）
- 全屏沉浸、常亮、离线可用（212 条采样全部打进安装包）
- 签名是本地 debug keystore（`android/debug.keystore`，口令 `android`），自己用没问题，
  上应用商店需要换正式签名。**该文件不入库**（`.gitignore` 排除 `*.keystore`）：`build.sh`
  发现缺失会自动生成一份，所以新克隆的仓库能直接打包，但签名是新的——手机上装过旧包的话
  要先 `adb uninstall com.keke.genshininst`，或把自己备份的 `debug.keystore` 放回 `android/`

安装：拷到手机点开安装（要允许"安装未知来源应用"），或 `adb install -r dist/genshin-instruments.apk`。
覆盖安装要求签名一致——如果换过 `debug.keystore`，先 `adb uninstall com.keke.genshininst`。

## 为什么不用 Gradle

AGP 需要联网拉依赖，而本机只装了 SDK 本体。这里用 SDK 自带的工具链手工拼包，
全流程离线、10 秒出包：

```
aapt2 compile  res            →  res.zip
aapt2 link     -A assets      →  unaligned.apk（含资源表、manifest、assets/www）
javac          →  d8          →  classes.dex（再塞进 apk）
zipalign -p 4  →  apksigner   →  dist/genshin-instruments.apk
```

跑：`bash android/build.sh`。脚本里 SDK 路径写死在 `SDK=`，换机器改一行。

## 壳是怎么做的

`android/src/com/keke/genshininst/MainActivity.java`，一个 Activity + WebView，
不依赖 AndroidX、不用任何第三方库。

关键点：**没有用 `file:///android_asset/`**。WebView 加载 `file://` 时，`fetch` 和
`<audio>` 会被同源策略和 CORS 拦，采样就播不出来。所以重写 `shouldInterceptRequest`，
把 `https://app.local/<path>` 映射到 `assets/www/<path>`，让页面跑在正常的 https 源上：

```java
if (url.startsWith("https://app.local/")) {
    InputStream in = getAssets().open("www/" + path);
    return new WebResourceResponse(mimeOf(path), null, 200, "OK", cors(), in);
}
```

再配 `setMediaPlaybackRequiresUserGesture(false)`，省掉"必须先点一下才能出声"的限制。
`MainActivity` 里还开了 `WebView.setWebContentsDebuggingEnabled(true)`，
调试时 `adb forward tcp:9222 localabstract:webview_devtools_remote_<pid>` 就能连 CDP。

## 横屏布局

手机横屏可用高度只有 300–420 dp，21 个键要一次看全，所以：

```css
.board{--board-d:min(calc((100vh - 92px)/3 - 9px), calc((100vw - 66px)/7 - 12px))}
```

键径取「高度三排」和「宽度七列」的较小值，永远不溢出。顶栏压到 39 dp、
乐器条 39 dp，`footer` 和提示文字在横屏隐藏；右侧 MIDI 面板变成抽屉（`≡` 按钮），
默认收起不挡琴键。

实测 2400×1080（411 dp 高）键径 **97 dp**，三排铺满、无滚动。

## 关于"乐器贴图"：两件事，别混

**模型贴图 ≠ 屏幕键面。** 前者是 3D 材质的 UV 展开图，后者是 UI。

### 模型贴图（有，但不是拿来贴键面的）

从 `Escartem/GenshinTextures` 的镜像 `kaiery/GenshinTextures` 拿到（按目录单文件下载，
不用下 12 GB）：

```
Texture2D/AvatarObj/Widget/TeyvatLyre/AvatarObj_Widget_TeyvatLyre_01_Tex_Diffuse.png   1024×1024
                              ..._Tex_Eff.png                                          1024×1024
Texture2D/AvatarObj/Widget/TeyvatLyreOld/AvatarObj_Widget_TeyvatLyreOld_01_Tex_Diffuse.png
Texture2D/AvatarObj/Widget/LudiHarpastum/...                                               512×512
```

已存在 `data/textures/`。打开看就知道：那是**琴身的 UV 展开图**（木纹块 + 藤蔓装饰面板 +
琴弦区），不是一张能贴的"琴键皮肤"。往键面上摊就是瞎凑——试过一次，纹理在 21 个键上重复，
像烧焦的板子，已回退。

它真正的用途是**渲染 3D 模型**：配 `Irminsul` 里 `Mesh` 那批 obj
（`AvatarObj_Widget_TeyvatLyre_01.obj` 等），贴上去就是游戏里角色抱的那把琴。

### 屏幕键面（没有 sprite，是代码画的）

翻遍 `Irminsul/AndroidExports/.../`：

| 位置 | 数量 | 结论 |
|---|---|---|
| `Texture2D/SpriteAtlasTexture-*` | 152 个图集 | 含 `ui_sprite_activity_MusicGame`，打开是音游活动的莲花/ui 装饰，**不是键面** |
| `Sprite/` | 3,056 张散图 | 有 `UI_Icon_Flashback_RemusNote_01..06`、`UI_Icon_MusicGame_Note_*` 等音符图标，**全是白色遮罩**（运行时染色），尺寸也小（111×64 一类） |
| `Shader/` | 0 | 解包器跳过 |

**没有**"半透明圆底 + Ω 音符符号"这样一个独立 sprite。结合截图判断：
圆底是运行时绘制的半透明圆，符号是**字体字形**（原神有一套自定义音乐符号字体，
`Font` 资源这次没导出）。

所以现在的实现（纯 CSS 圆形键 + 简谱/音名/字母）不是"凑合"，是**最接近的复刻方式**：
游戏里那几个元素本来就不是图片。

### 参考：手碟项目是怎么做的

`../roco-handpan/web/assets/icons/manifest.json` 里记着每个图标的出处：

```json
{ "source": "MainUIStatic.atlas",
  "icons": { "num1.png": { "kind": "number", "note": 1, "size": [128,128],
                           "atlas_uv": { "x": 1251, "y": 561, "w": 100, "h": 100 } } } }
```

也就是**从罗克的 UI 图集里按 UV 坐标切出 128×128 的图标**，`disk.png` 是圆底，`num1–7.png` 是数字。
原神这边同样是"图集 + UV"的机制，但**键面元素根本不进图集**（见上），所以这套搬不过来。

真要更像游戏，可行的是复刻字体字形（SVG 画那个 Ω 符号），而不是找图。
