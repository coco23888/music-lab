package vip.rocom.handpan;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.ContextThemeWrapper;
import android.view.GestureDetector;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowMetrics;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.Arrays;

/**
 * 左上角一块小窗。认出九个点后，按选项留下半透明框或彻底隐藏，五秒后按谱点。
 * 双击左上角会停，并把小窗恢复出来。前台通知用来不被系统杀掉，通知里也能停。
 *
 * <p>小窗有三种样子：展开（整块面板）、收起（一条「手碟 · 展开」，进游戏前先收起来）、
 * 隐藏（点按中 / 截屏那一刻，整块缩到 1×1）。收起状态记在 SharedPreferences 里，
 * 下次点「对准」还按上次的样子出来。
 *
 * <p>整首点完先空 5 秒再恢复小窗——用户常在录屏，弹早了就把画面毁了。
 *
 * <p>识别结果一律先画在全屏校准层上给用户核对：认准了点「开始」才倒计时；
 * 只认出一部分或有歧义时，带着建议点位进手动校准；校准层吃掉所有触摸，不会点到游戏。
 */
public class PlayService extends Service {
    static final String ACTION_SHOW = "vip.rocom.handpan.SHOW";
    static final String ACTION_STOP = "vip.rocom.handpan.STOP";

    private static final int NOTE_ID = 42;
    private static final String CHANNEL = "handpan.tap";
    private static final long COUNTDOWN_MS = 5000;
    /** 整首点完先别弹回小窗，留着让游戏画面自己收尾。 */
    private static final long RESTORE_MS = 5000;
    /** 开关是开的但服务没连上时，先等它自己接回来再判死。 */
    private static final long ATTACH_WAIT_MS = 3000;
    private static final long ATTACH_POLL_MS = 200;
    private static final long LEAD_MS = 35;
    private static final long CHORD_MS = 30;
    private static final long SPLIT_GAP_MS = 120;
    private static final long MIN_BATCH_MS = 400;
    private static final long MAX_BATCH_MS = 1500;
    /** 系统提示是浅色卡片，会和手碟圆粘成一块。先撤掉，等它离屏再截。 */
    private static final long SHOT_DELAY_MS = 400;
    private static final String PREFS = "handpan";
    private static final String KEY_KEEP_FRAME = "keepFrame";
    private static final String KEY_COLLAPSED = "collapsed";
    private static final String KEY_CALIB = "calib.v1";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final float[] pointX = new float[128];
    private final float[] pointY = new float[128];
    private final boolean[] hasPoint = new boolean[128];

    private ContextThemeWrapper views;
    private WindowManager windows;
    private WindowManager.LayoutParams layout;
    private boolean overlayFailed;
    private FrameLayout root;
    private LinearLayout panel;
    private TextView bar;
    private View hotspot;
    private TextView hintView;
    private TextView statusView;
    private Button recognizeButton;
    private Button batteryButton;
    private Button frameButton;
    private Button reconnectButton;
    private GradientDrawable frameMark;
    private boolean keepFrame;
    private boolean collapsed;
    private boolean added;
    private int session;
    private int shotToken;
    private Toast currentToast;
    private boolean playing;
    private ScoreBoard.Snapshot score;
    private int nextIndex;
    private long t0;
    private String noteText = "等待识别";
    private Button manualButton;
    private Button reuseButton;
    private FrameLayout calibRoot;
    private CalibrationView calibView;
    private TextView calibHint;
    private Button calibUndo;
    private Button calibRedo;
    private Button calibConfirm;
    private Calibration calib;
    private boolean calibAdded;
    private String lastDetail = "";

    @Override
    public void onCreate() {
        super.onCreate();
        views = new ContextThemeWrapper(this, R.style.Theme_Handpan);
        createChannel();
        startInForeground();
        buildOverlay();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? ACTION_SHOW : intent.getAction();
        if (ACTION_STOP.equals(action)) {
            shutdown();
            return START_NOT_STICKY;
        }
        if (overlayFailed) {
            note("悬浮窗没挂上");
            return START_NOT_STICKY;
        }
        cancelWork();
        removeCalibration();
        showIdle();
        setStatus("先打开游戏里的手碟，再点识别");
        note("等待识别");
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        main.removeCallbacksAndMessages(null);
        cancelWork();
        removeOverlay();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void recognize() {
        int token = ++shotToken;
        cancelToast();
        removeCalibration();
        if (TapService.get() == null) {
            waitForTaps(token, SystemClock.uptimeMillis() + ATTACH_WAIT_MS);
            return;
        }
        startShot(token);
    }

    /** 开关是开的、服务却没连上：先等两三秒（系统常常过一会儿才把服务接回来）。 */
    private void waitForTaps(int token, long deadline) {
        if (token != shotToken) return;
        if (TapService.get() != null) {
            startShot(token);
            return;
        }
        if (SystemClock.uptimeMillis() >= deadline) {
            offerReconnect();
            return;
        }
        if (statusView != null) setStatus("无障碍在，服务还没接上，等一下…");
        main.postDelayed(() -> waitForTaps(token, deadline), ATTACH_POLL_MS);
    }

    private void startShot(int token) {
        setReconnectVisible(false);
        PadFinder.Options exclude = ownBounds();
        hideForShot();
        main.postDelayed(() -> captureNow(token, exclude), SHOT_DELAY_MS);
    }

    /**
     * 无障碍开关关着、或者开着但系统把服务断开了（锁屏、更新、省电之后常见）。
     * 后者不是「没授权」，App 也没法自己重连——只能去详情页把开关关一下再打开。
     */
    private void offerReconnect() {
        boolean granted = TapService.enabledInSettings(this);
        removeCalibration();
        showIdle();
        setReconnectVisible(true);
        setStatus(granted
            ? "无障碍开关是开的，但系统把服务断开了。点「重连无障碍」→ 在那一页把开关关一下再打开，回来再点识别（只需这一次）"
            : "无障碍没开。点「重连无障碍」去打开「手碟」；开一次就一直有效，不用每次授权");
        note(granted ? "无障碍断开了，需要重连" : "无障碍没开");
    }

    /**
     * 直接跳到「手碟」那一页的无障碍开关。开关就在眼前，关一下再打开比在列表里翻快得多。
     *
     * <p>这两个常量是系统 @SystemApi（`Settings.ACTION_ACCESSIBILITY_DETAILS_SETTINGS`），
     * 公开 SDK 里没有，只能写字面量；解不开就退回无障碍列表页。
     */
    private void openAccessibilityDetail() {
        Intent intent = new Intent("android.settings.ACCESSIBILITY_DETAILS_SETTINGS");
        intent.putExtra("android.provider.extra.ACCESSIBILITY_SERVICE_COMPONENT_NAME",
            new android.content.ComponentName(this, TapService.class).flattenToString());
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            startActivity(intent);
        } catch (RuntimeException ex) {
            try {
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            } catch (RuntimeException ignored) {
                toast("请到系统设置的无障碍里打开「手碟」");
            }
        }
    }

    private void captureNow(int token, PadFinder.Options exclude) {
        if (token != shotToken || statusView == null) return;
        TapService taps = TapService.get();
        if (taps == null) {
            offerReconnect();
            return;
        }
        taps.capture(exclude, found -> {
            if (token != shotToken || statusView == null) return;
            onFound(found);
        });
    }

    private void onFound(PadFinder.Result found) {
        lastDetail = found.detail == null ? "" : found.detail;
        Calibration c = new Calibration(currentScreen());
        switch (found.status) {
            case OK:
                c.prefill(found.dots);
                showCalibration(c, "认出九个点（绿=高置信看见）。核对键名位置，没问题点「开始」；不准就拖动修正");
                break;
            case PARTIAL:
            case AMBIGUOUS:
                c.prefill(found.suggestion);
                showCalibration(c, found.message);
                break;
            default:
                showIdle();
                setStatus(found.message + "\n可以点「手动校准」按顺序点九个键");
                break;
        }
    }

    /** 用户在校准层点了「开始/保存」。 */
    private void confirmCalibration() {
        if (calib == null) return;
        String bad = calib.confirm(dp(18));
        if (bad != null) {
            if (calibHint != null) calibHint.setText(bad);
            return;
        }
        PadFinder.Dot[] dots = calib.toDots();
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_CALIB, calib.serialize()).apply();
        removeCalibration();
        usePoints(dots);
    }

    private void reuseCalibration() {
        String saved = getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_CALIB, null);
        Calibration.Loaded loaded = Calibration.load(saved, currentScreen(), dp(18));
        if (loaded.dots == null) {
            setStatus(loaded.reason);
            if (saved != null && !saved.isEmpty() && loaded.reason.startsWith("上次校准已失效")) {
                getSharedPreferences(PREFS, MODE_PRIVATE).edit().remove(KEY_CALIB).apply();
            }
            refreshReuse();
            return;
        }
        // 读回的点也先画出来让用户确认，不直接开点。
        Calibration c = new Calibration(currentScreen());
        c.prefill(loaded.dots);
        showCalibration(c, "这是上次保存的点位。确认游戏界面没挪动再点「开始」");
    }

    private void startManual() {
        cancelWork();
        showCalibration(new Calibration(currentScreen()),
            "按顺序点九个键的中心：上排 1̇ 2̇ 3̇ → 中排 3 4 5 6 7 → 下面 6̣");
    }

    private void usePoints(PadFinder.Dot[] dots) {
        ScoreBoard.Snapshot snap = ScoreBoard.get();
        Arrays.fill(hasPoint, false);
        for (PadFinder.Dot dot : dots) {
            if (dot.midi < 0 || dot.midi >= hasPoint.length) continue;
            hasPoint[dot.midi] = true;
            pointX[dot.midi] = dot.x;
            pointY[dot.midi] = dot.y;
        }
        if (snap == null || snap.notes.length == 0) {
            showIdle();
            setStatus("九个点已确认并保存，还没有谱。先贴上谱，再点「用上次校准」");
            return;
        }
        score = snap;
        int token = cancelWork();
        hideToHotspot();
        note(keepFrame ? "5 秒后开始。双击左上角的框停止" : "5 秒后开始。双击左上角停止");
        main.postDelayed(() -> beginPlay(token), COUNTDOWN_MS);
    }

    private void beginPlay(int token) {
        if (token != session || score == null || score.notes.length == 0) return;
        playing = true;
        nextIndex = 0;
        t0 = SystemClock.uptimeMillis() + LEAD_MS;
        keepScreen(true);
        String title = score.title == null || score.title.isEmpty() ? "" : " · " + score.title;
        note("正在点按" + title);
        pump(token);
    }

    private void pump(int token) {
        if (token != session || !playing || score == null) return;
        TapService taps = TapService.get();
        if (taps == null) {
            cancelWork();
            showIdle();
            setStatus("无障碍服务不在了");
            note("无障碍服务不在了");
            return;
        }
        long now = SystemClock.uptimeMillis();
        int maxStrokes = TapService.maxStrokes();
        long maxDur = TapService.maxDuration();
        if (maxDur > 200) maxDur -= 80;
        long window = Math.min(MAX_BATCH_MS, maxDur);
        ScoreBoard.Note[] notes = score.notes;
        ArrayList<TapService.Stroke> strokes = new ArrayList<>();
        int start = nextIndex;
        int i = start;
        long lastDue = Long.MIN_VALUE;
        long lastRel = 0;
        while (i < notes.length) {
            long due = t0 + Math.round(notes[i].time / score.rate * 1000.0);
            long rel = due - now - LEAD_MS;
            if (rel < 0) rel = 0;
            if (strokes.isEmpty() && rel > 80) {
                nextIndex = i;
                long wait = Math.max(20, rel - 60);
                main.postDelayed(() -> pump(token), wait);
                return;
            }
            if (lastDue != Long.MIN_VALUE) {
                boolean chord = due - lastDue <= CHORD_MS;
                boolean tooLong = rel + TapService.TAP_MS > window;
                boolean rest = due - lastDue >= SPLIT_GAP_MS && lastRel >= MIN_BATCH_MS;
                boolean full = strokes.size() >= maxStrokes;
                if (!chord && (tooLong || rest || full)) break;
                if (chord && (strokes.size() >= maxStrokes || rel + TapService.TAP_MS > maxDur)) break;
            }
            int midi = notes[i].midi;
            if (midi >= 0 && midi < hasPoint.length && hasPoint[midi]) {
                strokes.add(new TapService.Stroke(pointX[midi], pointY[midi], rel));
                lastDue = due;
                lastRel = rel;
            }
            i++;
        }
        nextIndex = i;
        if (strokes.isEmpty()) {
            if (nextIndex >= notes.length || nextIndex <= start) finishPlay(token);
            else main.post(() -> pump(token));
            return;
        }
        boolean accepted = taps.play(strokes, ok -> {
            if (token != session) return;
            if (!ok) {
                cancelWork();
                showIdle();
                setStatus("点按被系统打断");
                note("点按被打断");
                return;
            }
            if (nextIndex >= score.notes.length) finishPlay(token);
            else pump(token);
        });
        if (!accepted) {
            cancelWork();
            showIdle();
            setStatus("系统没有收下这次点击");
            note("点击没送出去");
        }
    }

    /**
     * 整首点完不马上弹回小窗：用户往往还在录屏，弹出来就白录了。
     * 先空着 RESTORE_MS，期间双击左上角照样能停；这 5 秒里开新活（cancelWork）会作废。
     */
    private void finishPlay(int token) {
        if (token != session) return;
        playing = false;
        keepScreen(false);
        note("点完了，5 秒后恢复小窗");
        main.postDelayed(() -> {
            if (token != session) return;
            showIdle();
            setStatus("点完了");
            note("点完了");
        }, RESTORE_MS);
    }

    private void stopByUser() {
        cancelWork();
        showIdle();
        setStatus("已停下");
        note("已停下");
        toast("已停下");
    }

    private int cancelWork() {
        boolean wasPlaying = playing;
        shotToken++;
        session++;
        playing = false;
        keepScreen(false);
        if (wasPlaying) {
            TapService taps = TapService.get();
            if (taps != null) taps.cancelInFlight();
        }
        return session;
    }

    private void askBattery() {
        PowerManager power = getSystemService(PowerManager.class);
        if (power != null && power.isIgnoringBatteryOptimizations(getPackageName())) {
            toast("已经允许后台运行");
            refreshBattery();
            return;
        }
        try {
            Intent intent = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:" + getPackageName()));
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (RuntimeException ex) {
            toast("请到系统设置里把「手碟」的电池设为无限制");
        }
    }

    private void buildOverlay() {
        windows = getSystemService(WindowManager.class);
        root = new FrameLayout(views);
        panel = new LinearLayout(views);
        panel.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(14);
        panel.setPadding(pad, dp(12), pad, dp(12));
        GradientDrawable background = new GradientDrawable();
        background.setColor(0xF0161B22);
        background.setCornerRadius(dp(16));
        panel.setBackground(background);
        panel.setLayoutParams(new FrameLayout.LayoutParams(dp(236), FrameLayout.LayoutParams.WRAP_CONTENT));

        keepFrame = getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(KEY_KEEP_FRAME, true);
        collapsed = getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(KEY_COLLAPSED, false);
        TextView title = label(versionLabel(), 15, 0xFFF2F5F8);
        title.setPadding(0, 0, 0, dp(4));
        hintView = label("", 12, 0xFF8B97A8);
        statusView = label("先打开游戏里的手碟，再点识别", 13, 0xFFE6EDF3);
        statusView.setPadding(0, dp(6), 0, 0);
        recognizeButton = button("识别点位", 0xFF4C8DFF);
        recognizeButton.setOnClickListener(v -> recognize());
        batteryButton = button("保持后台", 0xFF2C3644);
        batteryButton.setOnClickListener(v -> askBattery());
        manualButton = button("手动校准", 0xFF2C3644);
        manualButton.setOnClickListener(v -> startManual());
        reuseButton = button("用上次校准", 0xFF2C3644);
        reuseButton.setOnClickListener(v -> reuseCalibration());
        frameButton = button("", 0xFF2C3644);
        frameButton.setOnClickListener(v -> toggleFrame());
        reconnectButton = button("重连无障碍", 0xFF8A5A12);
        reconnectButton.setOnClickListener(v -> openAccessibilityDetail());
        reconnectButton.setVisibility(View.GONE);

        // 标题右边挂「收起」：进游戏前先把小窗缩成一条，别挡视线。
        LinearLayout header = new LinearLayout(views);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        title.setLayoutParams(new LinearLayout.LayoutParams(0,
            LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        Button fold = chip("收起");
        fold.setOnClickListener(v -> collapse());
        header.addView(title);
        header.addView(fold);

        panel.addView(header);
        panel.addView(hintView);
        panel.addView(statusView);
        panel.addView(recognizeButton);
        panel.addView(reconnectButton);
        panel.addView(manualButton);
        panel.addView(reuseButton);
        panel.addView(batteryButton);
        panel.addView(frameButton);
        applyFrameChoice();

        bar = label("手碟 · 展开", 12, 0xFFE6EDF3);
        bar.setGravity(Gravity.CENTER);
        bar.setPadding(dp(14), dp(10), dp(14), dp(10));
        GradientDrawable barBg = new GradientDrawable();
        barBg.setColor(0xC8161B22);
        barBg.setCornerRadius(dp(20));
        barBg.setStroke(dp(1), 0x66F2F5F8);
        bar.setBackground(barBg);
        bar.setContentDescription("展开小窗");
        bar.setOnClickListener(v -> expand());
        bar.setVisibility(View.GONE);

        hotspot = new View(views);
        frameMark = new GradientDrawable();
        frameMark.setColor(0xB3161B22);
        frameMark.setCornerRadius(dp(14));
        frameMark.setStroke(dp(1), 0xA0F2F5F8);
        hotspot.setBackground(frameMark);
        hotspot.setContentDescription("双击停止");
        hotspot.setLayoutParams(new FrameLayout.LayoutParams(dp(52), dp(52)));
        GestureDetector detector = new GestureDetector(views, new GestureDetector.SimpleOnGestureListener() {
            @Override
            public boolean onDoubleTap(MotionEvent event) {
                stopByUser();
                return true;
            }
        });
        hotspot.setOnTouchListener((view, event) -> {
            detector.onTouchEvent(event);
            return true;
        });
        hotspot.setVisibility(View.GONE);

        root.addView(panel);
        root.addView(bar);
        root.addView(hotspot);

        layout = new WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT);
        layout.gravity = Gravity.TOP | Gravity.START;
        layout.x = dp(10);
        layout.y = statusBarHeight() + dp(6);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            layout.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        try {
            windows.addView(root, layout);
            added = true;
            refreshBattery();
        } catch (RuntimeException ex) {
            overlayFailed = true;
            toast("悬浮窗没有挂上");
            note("悬浮窗没挂上");
        }
    }

    private void showIdle() {
        if (panel == null) return;
        panel.setVisibility(collapsed ? View.GONE : View.VISIBLE);
        if (bar != null) bar.setVisibility(collapsed ? View.VISIBLE : View.GONE);
        hotspot.setVisibility(View.GONE);
        layout.width = WindowManager.LayoutParams.WRAP_CONTENT;
        layout.height = WindowManager.LayoutParams.WRAP_CONTENT;
        keepScreen(false);
        updateWindow();
        refreshBattery();
        refreshReuse();
        setReconnectVisible(TapService.get() == null);
        // 冷启动时无障碍常常晚一秒才接上，别一上来就摆个「重连」吓人。
        main.postDelayed(() -> {
            if (panel != null) setReconnectVisible(TapService.get() == null);
        }, 1500);
    }

    /** 收起：只留一条「手碟」，点一下再展开。进游戏前先收起来用。 */
    private void collapse() {
        collapsed = true;
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(KEY_COLLAPSED, true).apply();
        showIdle();
    }

    private void expand() {
        collapsed = false;
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(KEY_COLLAPSED, false).apply();
        showIdle();
    }

    private void setReconnectVisible(boolean show) {
        if (reconnectButton != null) reconnectButton.setVisibility(show ? View.VISIBLE : View.GONE);
    }

    /** 截屏前把小窗缩成一个点。大窗口即使内容藏了，仍可能留在画面里。 */
    private void hideForShot() {
        if (panel != null) panel.setVisibility(View.GONE);
        if (bar != null) bar.setVisibility(View.GONE);
        if (hotspot != null) hotspot.setVisibility(View.GONE);
        if (layout == null) return;
        layout.width = 1;
        layout.height = 1;
        keepScreen(false);
    }

    private void hideToHotspot() {
        if (panel == null) return;
        panel.setVisibility(View.GONE);
        if (bar != null) bar.setVisibility(View.GONE);
        hotspot.setVisibility(View.VISIBLE);
        hotspot.setBackground(keepFrame ? frameMark : null);
        if (!keepFrame) hotspot.setBackgroundColor(Color.TRANSPARENT);
        layout.width = dp(52);
        layout.height = dp(52);
        keepScreen(true);
    }

    private void toggleFrame() {
        keepFrame = !keepFrame;
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(KEY_KEEP_FRAME, keepFrame).apply();
        applyFrameChoice();
    }

    private void applyFrameChoice() {
        if (frameButton != null) {
            frameButton.setText(keepFrame ? "留下半透明框" : "彻底隐藏");
        }
        if (hintView != null) {
            hintView.setText(keepFrame
                ? "认准后留下半透明框，双击它就停"
                : "认准后彻底隐藏，双击左上角就停");
        }
    }

    private String versionLabel() {
        try {
            String name = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            if (name != null && !name.isEmpty()) return "手碟 " + name;
        } catch (PackageManager.NameNotFoundException ignored) {
            // 标题就用应用名。
        }
        return "手碟";
    }

    private void keepScreen(boolean on) {
        if (layout == null) return;
        int flag = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON;
        if (on) layout.flags |= flag;
        else layout.flags &= ~flag;
        updateWindow();
    }

    private void updateWindow() {
        if (!added || windows == null || root == null) return;
        try {
            windows.updateViewLayout(root, layout);
        } catch (RuntimeException ignored) {
            // 窗口已经被拿走。
        }
    }

    private void removeOverlay() {
        removeCalibration();
        if (!added || windows == null || root == null) return;
        try {
            windows.removeView(root);
        } catch (RuntimeException ignored) {
            // 已经不在了。
        }
        added = false;
    }

    /** 截图前记下自己悬浮窗的真实屏幕边界，万一窗口还没来得及缩掉也不会被当成键。 */
    private PadFinder.Options ownBounds() {
        if (!added || root == null || root.getWidth() <= 0) return new PadFinder.Options(null, 0.01);
        int[] at = new int[2];
        root.getLocationOnScreen(at);
        PadFinder.Rect r = new PadFinder.Rect(at[0], at[1], at[0] + root.getWidth(), at[1] + root.getHeight());
        return new PadFinder.Options(new PadFinder.Rect[] {r}, 0.01);
    }

    /** 截图/手势所在的整块屏幕：尺寸、方向、系统栏和刘海边距。变了就让保存的校准失效。 */
    private Calibration.Screen currentScreen() {
        WindowMetrics metrics = windows.getMaximumWindowMetrics();
        android.graphics.Rect b = metrics.getBounds();
        Insets in = metrics.getWindowInsets().getInsetsIgnoringVisibility(
            WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
        int rotation = Surface.ROTATION_0;
        android.view.Display display = getSystemService(android.hardware.display.DisplayManager.class)
            .getDisplay(android.view.Display.DEFAULT_DISPLAY);
        if (display != null) rotation = display.getRotation();
        return new Calibration.Screen(b.width(), b.height(), rotation, in.left, in.top, in.right, in.bottom);
    }

    private void showCalibration(Calibration c, String hint) {
        if (overlayFailed || windows == null) return;
        calib = c;
        if (calibRoot == null) buildCalibration();
        if (panel != null) panel.setVisibility(View.GONE);
        if (bar != null) bar.setVisibility(View.GONE);
        if (hotspot != null) hotspot.setVisibility(View.GONE);
        layout.width = 1;
        layout.height = 1;
        updateWindow();
        calibView.bind(c, why -> refreshCalibration(why));
        calibHint.setText(hint);
        if (!calibAdded) {
            WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                    | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                    | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
            lp.gravity = Gravity.TOP | Gravity.START;
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
            lp.setFitInsetsTypes(0);
            try {
                windows.addView(calibRoot, lp);
                calibAdded = true;
            } catch (RuntimeException ex) {
                calib = null;
                showIdle();
                setStatus("校准层挂不上：" + ex.getMessage());
                return;
            }
        }
        refreshCalibration(null);
        note("请在屏幕上核对九个点");
    }

    private void buildCalibration() {
        calibRoot = new FrameLayout(views);
        calibView = new CalibrationView(views);
        calibRoot.addView(calibView, new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        // 校准层顶部这条工具条，别和收起来的 bar 同名（那是另一个字段）。
        LinearLayout calibBar = new LinearLayout(views);
        calibBar.setOrientation(LinearLayout.VERTICAL);
        calibBar.setPadding(dp(12), dp(8), dp(12), dp(8));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xE6161B22);
        bg.setCornerRadius(dp(14));
        calibBar.setBackground(bg);
        calibHint = label("", 13, 0xFFE6EDF3);
        calibBar.addView(calibHint);
        LinearLayout row = new LinearLayout(views);
        row.setOrientation(LinearLayout.HORIZONTAL);
        calibUndo = small("撤销", 0xFF2C3644, v -> { calib.undo(); calibView.invalidate(); refreshCalibration(null); });
        calibRedo = small("重做", 0xFF2C3644, v -> { calib.redo(); calibView.invalidate(); refreshCalibration(null); });
        Button clear = small("清空", 0xFF2C3644, v -> { calib.clear(); calibView.invalidate(); refreshCalibration(null); });
        Button again = small("重识别", 0xFF2C3644, v -> recognize());
        Button cancel = small("取消", 0xFF6E2C2C, v -> { removeCalibration(); showIdle(); setStatus("已取消校准"); });
        calibConfirm = small("开始", 0xFF238636, v -> confirmCalibration());
        row.addView(calibUndo);
        row.addView(calibRedo);
        row.addView(clear);
        row.addView(again);
        row.addView(cancel);
        row.addView(calibConfirm);
        calibBar.addView(row);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT,
            Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        lp.topMargin = statusBarHeight();
        calibRoot.addView(calibBar, lp);
    }

    private void refreshCalibration(String why) {
        if (calib == null || calibHint == null) return;
        calibUndo.setEnabled(calib.canUndo());
        calibRedo.setEnabled(calib.canRedo());
        int next = calib.next();
        String bad = next < 0 ? calib.validate(dp(18)) : null;
        calibConfirm.setEnabled(next < 0 && bad == null);
        if (why != null) calibHint.setText(why);
        else if (next >= 0) calibHint.setText("已放 " + calib.count() + "/9，下一个点 " + PadFinder.NAMES[next]
            + "。点已有的点可以拖动");
        else if (bad != null) calibHint.setText("还不能用：" + bad);
        else calibHint.setText("九个点齐了（绿=看见 橙虚线=近似需调整 黄虚线=推断需确认 蓝=手动）。核对无误点「开始」");
    }

    private void removeCalibration() {
        if (calibAdded && windows != null && calibRoot != null) {
            try {
                windows.removeView(calibRoot);
            } catch (RuntimeException ignored) {
                // 已经不在了。
            }
        }
        calibAdded = false;
        calib = null;
    }

    private void refreshReuse() {
        if (reuseButton == null) return;
        String saved = getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_CALIB, null);
        reuseButton.setVisibility(saved == null ? View.GONE : View.VISIBLE);
    }

    /** 标题栏里的小按钮：40dp 的方块会喧宾夺主，压到 30dp、无底只留浅字。 */
    private Button chip(String text) {
        Button b = new Button(views);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextColor(0xFF8B97A8);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0x332C3644);
        bg.setCornerRadius(dp(10));
        b.setBackground(bg);
        b.setBackgroundTintList(null);
        b.setStateListAnimator(null);
        b.setMinHeight(0);
        b.setMinimumHeight(0);
        b.setMinimumWidth(0);
        b.setPadding(dp(10), 0, dp(10), 0);
        b.setLayoutParams(new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT, dp(30)));
        return b;
    }

    private Button small(String text, int color, View.OnClickListener click) {
        Button b = button(text, color);
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(38));
        p.setMarginEnd(dp(6));
        p.topMargin = dp(6);
        b.setLayoutParams(p);
        b.setPadding(dp(10), 0, dp(10), 0);
        b.setOnClickListener(click);
        return b;
    }

    private void refreshBattery() {
        if (batteryButton == null) return;
        PowerManager power = getSystemService(PowerManager.class);
        boolean allowed = power != null && power.isIgnoringBatteryOptimizations(getPackageName());
        batteryButton.setText(allowed ? "已允许后台" : "保持后台");
        batteryButton.setEnabled(!allowed);
    }

    private void setStatus(String text) {
        if (statusView != null) statusView.setText(text);
    }

    private void toast(String text) {
        cancelToast();
        currentToast = Toast.makeText(this, text, Toast.LENGTH_LONG);
        currentToast.show();
    }

    private void cancelToast() {
        if (currentToast == null) return;
        currentToast.cancel();
        currentToast = null;
    }

    private TextView label(String text, int sp, int color) {
        TextView view = new TextView(views);
        view.setText(text);
        view.setTextColor(color);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        return view;
    }

    private Button button(String text, int color) {
        Button view = new Button(views);
        view.setText(text);
        view.setAllCaps(false);
        view.setTextColor(0xFFF7FBFF);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(12));
        view.setBackgroundTintList(null);
        view.setBackground(drawable);
        view.setStateListAnimator(null);
        view.setMinHeight(dp(40));
        view.setMinimumHeight(dp(40));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, dp(40));
        params.topMargin = dp(8);
        view.setLayoutParams(params);
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private int statusBarHeight() {
        int id = getResources().getIdentifier("status_bar_height", "dimen", "android");
        if (id <= 0) return dp(24);
        return getResources().getDimensionPixelSize(id);
    }

    private void shutdown() {
        main.removeCallbacksAndMessages(null);
        cancelWork();
        removeOverlay();
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private void createChannel() {
        NotificationChannel channel = new NotificationChannel(
            CHANNEL, getString(R.string.notification_channel), NotificationManager.IMPORTANCE_LOW);
        channel.setDescription("手碟在按谱点击时会留着这条通知");
        channel.setShowBadge(false);
        getSystemService(NotificationManager.class).createNotificationChannel(channel);
    }

    private void startInForeground() {
        Notification notification = buildNotification();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(NOTE_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(NOTE_ID, notification);
        }
    }

    private void note(String text) {
        noteText = text;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
            && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        getSystemService(NotificationManager.class).notify(NOTE_ID, buildNotification());
    }

    private Notification buildNotification() {
        Intent open = new Intent(this, MainActivity.class)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPending = PendingIntent.getActivity(this, 0, open,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Intent stop = new Intent(this, PlayService.class).setAction(ACTION_STOP);
        PendingIntent stopPending = PendingIntent.getService(this, 1, stop,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(noteText)
            .setStyle(new Notification.BigTextStyle().bigText(noteText))
            .setSmallIcon(R.drawable.ic_notification)
            .setContentIntent(openPending)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setLocalOnly(true)
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setShowWhen(false)
            .addAction(new Notification.Action.Builder(
                null, getString(R.string.notification_stop), stopPending).build())
            .build();
    }
}
