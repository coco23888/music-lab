package vip.rocom.handpan;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.hardware.HardwareBuffer;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.TextUtils;
import android.util.Log;
import android.view.Display;
import android.view.accessibility.AccessibilityEvent;

import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/**
 * 无障碍只做两件事：用户点「识别」时截一张屏，以及按已经认出的九个圆点下去。
 * 不读别的窗口里的文字。
 */
public class TapService extends AccessibilityService {
    private static final String TAG = "Handpan";
    private static final int MAX_WIDTH = 640;
    static final long TAP_MS = 48;

    private static volatile TapService instance;

    private final Handler main = new Handler(Looper.getMainLooper());
    private ExecutorService pixels;

    public static TapService get() {
        return instance;
    }

    /**
     * 系统里「手碟」的无障碍开关是不是开着。
     *
     * <p>注意这只说明开关开着，**不代表服务连上了**：锁屏、应用更新、省电策略之后，
     * 系统会把服务断开却把开关留在打开状态，这时 get() 是 null，得去详情页关一下再开。
     * 这两个状态要分开说，不然用户看到的永远是「没开、再去授权一次」。
     */
    static boolean enabledInSettings(Context ctx) {
        if (Settings.Secure.getInt(ctx.getContentResolver(), Settings.Secure.ACCESSIBILITY_ENABLED, 0) != 1) {
            return false;
        }
        String enabled = Settings.Secure.getString(
            ctx.getContentResolver(), Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
        if (enabled == null || enabled.isEmpty()) return false;
        String me = new ComponentName(ctx, TapService.class).flattenToString();
        TextUtils.SimpleStringSplitter splitter = new TextUtils.SimpleStringSplitter(':');
        splitter.setString(enabled);
        while (splitter.hasNext()) {
            if (me.equalsIgnoreCase(splitter.next())) return true;
        }
        return false;
    }

    public static int maxStrokes() {
        int n = GestureDescription.getMaxStrokeCount();
        return n < 2 ? 10 : n;
    }

    public static long maxDuration() {
        return GestureDescription.getMaxGestureDuration();
    }

    public static final class Stroke {
        public final float x;
        public final float y;
        public final long startMs;

        public Stroke(float x, float y, long startMs) {
            this.x = x;
            this.y = y;
            this.startMs = startMs;
        }
    }

    public interface Done {
        void onDone(boolean ok);
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
        if (pixels == null) pixels = Executors.newSingleThreadExecutor();
        Log.i(TAG, "accessibility connected");
    }

    @Override
    public void onDestroy() {
        if (instance == this) instance = null;
        if (pixels != null) pixels.shutdownNow();
        super.onDestroy();
    }

    /** 系统解绑（关开关、锁屏回收）时先断掉引用，免得外面拿到一个已经不能用的实例。 */
    @Override
    public boolean onUnbind(Intent intent) {
        if (instance == this) instance = null;
        Log.i(TAG, "accessibility unbound");
        return super.onUnbind(intent);
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        // 不看窗口内容。截屏只在用户点识别时发生。
    }

    @Override
    public void onInterrupt() {
    }

    public void capture(Consumer<PadFinder.Result> onMain) {
        capture(PadFinder.Options.none(), onMain);
    }

    /** exclude 用屏幕像素给出（例如自己悬浮窗的真实边界），这里换算到缩小后的分析图上。 */
    public void capture(PadFinder.Options exclude, Consumer<PadFinder.Result> onMain) {
        ExecutorService exec = pixels;
        if (exec == null) {
            main.post(() -> onMain.accept(PadFinder.Result.fail("无障碍服务还没连上", 0)));
            return;
        }
        try {
            takeScreenshot(Display.DEFAULT_DISPLAY, exec, new TakeScreenshotCallback() {
                @Override
                public void onSuccess(ScreenshotResult result) {
                    PadFinder.Result found = analyze(result, exclude);
                    main.post(() -> onMain.accept(found));
                }

                @Override
                public void onFailure(int errorCode) {
                    PadFinder.Result found = PadFinder.Result.fail(reason(errorCode), 0);
                    main.post(() -> onMain.accept(found));
                }
            });
        } catch (RuntimeException ex) {
            Log.w(TAG, "screenshot failed", ex);
            main.post(() -> onMain.accept(PadFinder.Result.fail("截图失败", 0)));
        }
    }

    /** @return false 表示系统没收下，调用方自己收场，这里不再回调。 */
    public boolean play(List<Stroke> strokes, Done done) {
        if (strokes == null || strokes.isEmpty()) return false;
        try {
            GestureDescription.Builder builder = new GestureDescription.Builder();
            for (Stroke stroke : strokes) {
                Path path = new Path();
                path.moveTo(stroke.x, stroke.y);
                path.lineTo(stroke.x + 1f, stroke.y);
                builder.addStroke(new GestureDescription.StrokeDescription(
                    path, Math.max(0, stroke.startMs), TAP_MS));
            }
            boolean accepted = dispatchGesture(builder.build(), new GestureResultCallback() {
                @Override
                public void onCompleted(GestureDescription gestureDescription) {
                    if (done != null) main.post(() -> done.onDone(true));
                }

                @Override
                public void onCancelled(GestureDescription gestureDescription) {
                    if (done != null) main.post(() -> done.onDone(false));
                }
            }, main);
            return accepted;
        } catch (RuntimeException ex) {
            Log.w(TAG, "gesture rejected", ex);
            return false;
        }
    }

    /** 再发一个极短的角上点击，把还没走完的那串点按停掉。 */
    public void cancelInFlight() {
        try {
            Path path = new Path();
            path.moveTo(1f, 1f);
            path.lineTo(1f, 2f);
            GestureDescription.Builder builder = new GestureDescription.Builder();
            builder.addStroke(new GestureDescription.StrokeDescription(path, 0, 20));
            dispatchGesture(builder.build(), null, null);
        } catch (RuntimeException ex) {
            Log.w(TAG, "cancel gesture failed", ex);
        }
    }

    private PadFinder.Result analyze(ScreenshotResult shot, PadFinder.Options exclude) {
        HardwareBuffer buffer = shot.getHardwareBuffer();
        Bitmap hardware = null;
        Bitmap soft = null;
        Bitmap small = null;
        try {
            if (buffer == null) return PadFinder.Result.fail("截图是空的", 0);
            hardware = Bitmap.wrapHardwareBuffer(buffer, shot.getColorSpace());
            if (hardware == null) return PadFinder.Result.fail("截图是空的", 0);
            soft = hardware.copy(Bitmap.Config.ARGB_8888, false);
            if (soft == null) return PadFinder.Result.fail("截图转不过来", 0);
            int bw = soft.getWidth();
            int bh = soft.getHeight();
            int dw = bw;
            int dh = bh;
            Bitmap src = soft;
            if (bw > MAX_WIDTH) {
                dw = MAX_WIDTH;
                dh = Math.max(1, (int) Math.round(bh * (MAX_WIDTH / (double) bw)));
                small = Bitmap.createScaledBitmap(soft, dw, dh, false);
                src = small;
            }
            int[] pixels = new int[dw * dh];
            src.getPixels(pixels, 0, dw, 0, 0, dw, dh);
            PadFinder.Options opt = (exclude == null ? PadFinder.Options.none() : exclude)
                .scale(dw / (double) bw, dh / (double) bh);
            PadFinder.Result found = PadFinder.find(pixels, dw, dh, opt);
            Log.i(TAG, "pad " + found.status + " " + found.detail);
            // 手势坐标用截图像素。无障碍截图和点击是同一套屏幕坐标。建议点位和候选也一起换算回去。
            return found.map(bw / (float) dw, bh / (float) dh);
        } catch (RuntimeException ex) {
            Log.w(TAG, "analyze failed", ex);
            return PadFinder.Result.fail("认点失败", 0);
        } finally {
            if (small != null && small != soft) small.recycle();
            if (soft != null) soft.recycle();
            if (hardware != null && hardware != soft) hardware.recycle();
            if (buffer != null) buffer.close();
        }
    }

    private static String reason(int errorCode) {
        if (errorCode == ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT) return "截得太勤了，等一下再识别";
        if (errorCode == ERROR_TAKE_SCREENSHOT_NO_ACCESSIBILITY_ACCESS) return "无障碍服务没开";
        if (errorCode == ERROR_TAKE_SCREENSHOT_SECURE_WINDOW) return "这层画面不能截";
        return "截图失败";
    }
}
