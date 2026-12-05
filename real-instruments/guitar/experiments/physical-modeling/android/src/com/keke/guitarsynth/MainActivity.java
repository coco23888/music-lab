package com.keke.guitarsynth;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

/**
 * 单页 WebView 壳：把 assets/www 通过 https://app.local/ 暴露成普通 https 源。
 * 这样页面的 fetch()（曲库 index.json、songs/*.mid）不会被 file:// 的同源策略拦掉。
 * 页面本体是 ../web/guitar_synth.html，构建时原样复制进来，不改源文件。
 */
public class MainActivity extends Activity {

    private static final String BASE = "https://app.local/";
    private static final int REQ_FILE = 1001;
    private WebView web;
    private ValueCallback<Uri[]> fileCallback;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#f5f1ea"));
        // 便于用 chrome://inspect / CDP 调试页面（发布版可去掉）
        WebView.setWebContentsDebuggingEnabled(true);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);   /* 用户通过系统选择器选的文件是 content://，必须允许 */
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setUseWideViewPort(false);
        s.setLoadWithOverviewMode(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);

        /* 出谱：MusicXML 交给原生存盘。WebView 里 a[download] 不生效，blob 也拿不到内容，
           所以走 JS 桥直接写文件。位置是应用私有目录，不需要存储权限。 */
        web.addJavascriptInterface(new SaveBridge(), "RocomSave");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                String url = req.getUrl().toString();
                if (!url.startsWith(BASE)) return null;
                String path = url.substring(BASE.length());
                int q = path.indexOf('?');
                if (q >= 0) path = path.substring(0, q);
                int h = path.indexOf('#');
                if (h >= 0) path = path.substring(0, h);
                if (path.isEmpty()) path = "index.html";
                try {
                    InputStream in = getAssets().open("www/" + path);
                    return new WebResourceResponse(mimeOf(path), null, 200, "OK", cors(), in);
                } catch (IOException e) {
                    return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found",
                            cors(), new ByteArrayInputStream("not found".getBytes()));
                }
            }
        });

        /* 页面的 <input type="file"> 在 WebView 里必须自己接，否则点了没反应 */
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> cb,
                                             FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = cb;
                try {
                    Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                    i.addCategory(Intent.CATEGORY_OPENABLE);
                    i.setType("*/*");            /* MIDI 的 MIME 各机型不统一，不按类型过滤 */
                    i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false);
                    startActivityForResult(Intent.createChooser(i, "选择 MIDI 文件"), REQ_FILE);
                    return true;
                } catch (Exception e) {
                    fileCallback = null;
                    return false;
                }
            }
        });

        setContentView(web);
        web.loadUrl(BASE + "index.html");
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req == REQ_FILE) {
            if (fileCallback != null) {
                Uri[] out = null;
                if (res == RESULT_OK && data != null) {
                    out = WebChromeClient.FileChooserParams.parseResult(res, data);
                }
                fileCallback.onReceiveValue(out);   /* 取消时传 null，否则页面会一直等 */
                fileCallback = null;
            }
            return;
        }
        super.onActivityResult(req, res, data);
    }

    /** 页面调 RocomSave.saveText(文件名, 文本) 把六线谱存到 files/scores/ 下 */
    private final class SaveBridge {
        @JavascriptInterface
        public String dir() {
            return scoreDir().getAbsolutePath();
        }

        @JavascriptInterface
        public boolean saveText(String name, String text) {
            try {
                File d = scoreDir();
                if (!d.exists() && !d.mkdirs()) return false;
                String safe = name == null ? "score.musicxml"
                        : name.replaceAll("[\\\\/:*?\"<>|]", "_");
                FileOutputStream fo = new FileOutputStream(new File(d, safe));
                OutputStreamWriter w = new OutputStreamWriter(fo, StandardCharsets.UTF_8);
                w.write(text == null ? "" : text);
                w.close();
                return true;
            } catch (Exception e) {
                return false;
            }
        }
    }

    private File scoreDir() {
        File base = getExternalFilesDir(null);
        if (base == null) base = getFilesDir();
        return new File(base, "scores");
    }

    private static Map<String, String> cors() {        Map<String, String> m = new HashMap<>();
        m.put("Access-Control-Allow-Origin", "*");
        m.put("Cache-Control", "no-store");
        return m;
    }

    private static String mimeOf(String p) {
        if (p.endsWith(".html")) return "text/html";
        if (p.endsWith(".css")) return "text/css";
        if (p.endsWith(".js")) return "application/javascript";
        if (p.endsWith(".json")) return "application/json";
        if (p.endsWith(".mid") || p.endsWith(".midi")) return "audio/midi";
        if (p.endsWith(".mp3")) return "audio/mpeg";
        if (p.endsWith(".ogg")) return "audio/ogg";
        if (p.endsWith(".wav")) return "audio/wav";
        if (p.endsWith(".png")) return "image/png";
        if (p.endsWith(".jpg") || p.endsWith(".jpeg")) return "image/jpeg";
        if (p.endsWith(".webp")) return "image/webp";
        if (p.endsWith(".svg")) return "image/svg+xml";
        if (p.endsWith(".woff2")) return "font/woff2";
        return "application/octet-stream";
    }

    @Override
    public void onBackPressed() {
        // 返回键先交给页面历史；键盘弹起时系统会先收键盘，不会误退出。
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.loadUrl("about:blank");
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
