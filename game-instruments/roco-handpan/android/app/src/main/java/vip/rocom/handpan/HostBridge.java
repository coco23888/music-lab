package vip.rocom.handpan;

import android.webkit.JavascriptInterface;

import org.json.JSONException;

/** 页面只提交已经解开的音，和「对准」这一下。不能从这里传入点击坐标。 */
public final class HostBridge {
    private final MainActivity activity;

    public HostBridge(MainActivity activity) {
        this.activity = activity;
    }

    @JavascriptInterface
    public void setScore(String json) {
        try {
            ScoreBoard.setJson(json);
        } catch (JSONException ex) {
            try {
                ScoreBoard.setJson(null);
            } catch (JSONException ignored) {
                // setJson(null) 不会抛。
            }
        }
    }

    @JavascriptInterface
    public void armGame() {
        activity.runOnUiThread(activity::armGame);
    }
}
