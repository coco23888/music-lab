package vip.rocom.handpan;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import androidx.webkit.WebViewAssetLoader;

import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;

/**
 * 演奏壳。页面和采样打进包里，转谱算法和曲子留在洛克工具箱网页。
 * 「对准」另挂悬浮窗：无障碍只在用户点识别后截屏，并按贴进来的谱点击。
 */
public class MainActivity extends Activity {
    private static final String TAG = "Handpan";
    private static final String START = "https://appassets.androidplatform.net/www/index.html";
    private static final int REQ_NOTIF = 41;

    private WebView web;
    private boolean pendingArm;
    private boolean waitingNotif;
    private boolean notifAsked;
    private boolean stopped;
    private String waitingFor;

    @Override
    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        // 页面在 assets/www/。前缀 /www/ 交给这里时已经去掉，要自己补回 www/。
        // 三个参数的 WebResourceResponse 状态码是 0，这台机的 WebView 会当成无效响应。
        WebViewAssetLoader loader = new WebViewAssetLoader.Builder()
            .addPathHandler("/www/", this::openBundled)
            .build();

        web = new WebView(this);
        web.setLayoutParams(new ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(web);
        web.setBackgroundColor(0xFF070A0F);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setTextZoom(100);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                Log.i(TAG, message.message() + " (" + message.lineNumber() + ")");
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return loader.shouldInterceptRequest(request.getUrl());
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                String ver = versionName();
                if (ver.isEmpty()) return;
                view.evaluateJavascript(
                    "(function(){var p=document.querySelector('.brand-text p');"
                        + "if(!p||p.dataset.ver)return;p.dataset.ver='1';"
                        + "p.textContent=p.textContent+' · "+ ver + "';})()",
                    null);
            }
        });
        web.addJavascriptInterface(new HostBridge(this), "HandpanHost");
        web.loadUrl(START);
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 只有真正离开过（去了系统设置）才继续。通知弹窗不算离开。
        if (pendingArm && stopped && !waitingNotif) {
            stopped = false;
            continueArm(true);
        }
    }

    @Override
    protected void onStop() {
        stopped = true;
        super.onStop();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_NOTIF) return;
        waitingNotif = false;
        stopped = false;
        if (pendingArm) continueArm(false);
    }

    /** 页面上的「对准」。权限没齐就送去系统设置，回来再继续。 */
    public void armGame() {
        pendingArm = true;
        stopped = false;
        continueArm(false);
    }

    private void continueArm(boolean returned) {
        if (!pendingArm || isFinishing()) return;
        if (needsNotif() && !notifAsked) {
            notifAsked = true;
            waitingNotif = true;
            waitingFor = "notif";
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF);
            return;
        }
        if (!Settings.canDrawOverlays(this)) {
            if (returned && "overlay".equals(waitingFor)) {
                pendingArm = false;
                waitingFor = null;
                toast("还没允许悬浮窗。点「对准」可以再试");
                return;
            }
            waitingFor = "overlay";
            try {
                startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:" + getPackageName())));
            } catch (RuntimeException ex) {
                pendingArm = false;
                waitingFor = null;
                toast("请到系统设置里允许「手碟」显示在其他应用上层");
                return;
            }
            toast("请允许「手碟」显示在其他应用上层");
            return;
        }
        if (!accessibilityOn()) {
            if (returned && "access".equals(waitingFor)) {
                pendingArm = false;
                waitingFor = null;
                toast("还没打开无障碍。点「对准」可以再试");
                return;
            }
            waitingFor = "access";
            try {
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
            } catch (RuntimeException ex) {
                pendingArm = false;
                waitingFor = null;
                toast("请到系统设置的无障碍里打开「手碟」");
                return;
            }
            toast("请在无障碍里打开「手碟」，用来认点和按谱点击");
            return;
        }
        waitingFor = null;
        pendingArm = false;
        try {
            startForegroundService(new Intent(this, PlayService.class).setAction(PlayService.ACTION_SHOW));
        } catch (RuntimeException ex) {
            toast("悬浮窗没有挂上");
        }
    }

    private boolean needsNotif() {
        return Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
            && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED;
    }

    /**
     * 开关开着就算通过；服务有没有连上是另一回事，由 PlayService 去等、去提示重连。
     * 这里如果也拿实例判断，用户会在「明明开着」的时候被反复弹去设置页。
     */
    private boolean accessibilityOn() {
        return TapService.enabledInSettings(this);
    }

    private String versionName() {
        try {
            String name = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            if (name == null) return "";
            for (int i = 0; i < name.length(); i++) {
                char c = name.charAt(i);
                boolean ok = (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z')
                    || (c >= 'a' && c <= 'z') || c == '.' || c == '_' || c == '-';
                if (!ok) return "";
            }
            return name;
        } catch (PackageManager.NameNotFoundException ex) {
            return "";
        }
    }

    private void toast(String text) {
        Toast.makeText(this, text, Toast.LENGTH_LONG).show();
    }

    @Override
    public void onBackPressed() {
        if (web == null) {
            super.onBackPressed();
            return;
        }
        web.evaluateJavascript(
            "(function(){var el=document.getElementById('io-panel');"
                + "if(el&&!el.hidden){el.hidden=true;return true;}return false;})()",
            value -> {
                if (!"true".equals(value)) moveTaskToBack(true);
            });
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }

    private WebResourceResponse openBundled(String path) {
        if (path == null || path.isEmpty() || path.startsWith("/") || path.contains("..") || path.contains("\\")) {
            return null;
        }
        String asset = "www/" + path;
        try {
            InputStream data = getAssets().open(asset, AssetManager.ACCESS_STREAMING);
            String mime = mimeOf(path);
            if (mime == null) mime = "application/octet-stream";
            boolean text = mime.startsWith("text/") || mime.endsWith("javascript") || mime.endsWith("json");
            String encoding = text ? "utf-8" : null;
            HashMap<String, String> headers = new HashMap<>();
            headers.put("Content-Type", encoding == null ? mime : mime + "; charset=utf-8");
            return new WebResourceResponse(mime, encoding, 200, "OK", headers, data);
        } catch (IOException ex) {
            Log.w(TAG, "missing " + asset);
            return null;
        }
    }

    private static String mimeOf(String path) {
        String name = path.toLowerCase();
        if (name.endsWith(".html")) return "text/html";
        if (name.endsWith(".js")) return "text/javascript";
        if (name.endsWith(".css")) return "text/css";
        if (name.endsWith(".json")) return "application/json";
        if (name.endsWith(".mp3")) return "audio/mpeg";
        if (name.endsWith(".png")) return "image/png";
        if (name.endsWith(".svg")) return "image/svg+xml";
        return null;
    }
}
