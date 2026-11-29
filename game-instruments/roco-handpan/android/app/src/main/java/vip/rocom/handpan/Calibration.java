package vip.rocom.handpan;

import java.util.ArrayList;
import java.util.Locale;

/**
 * 手动校准：按顺序点九个键的中心，或在自动建议上拖动修正。纯 Java，不碰 Android。
 *
 * <p>顺序就是 {@link PadFinder#NAMES}：上排 1̇ 2̇ 3̇，中排 3 4 5 6 7，下面 6̣。
 * 支持撤销/重做/清空；确认前做布局校验，不合理就拒绝并说明原因。
 * 保存时绑定屏幕宽高、方向和系统栏边距，换了任何一个就失效，需要重新校准。
 */
public final class Calibration {
    public static final int COUNT = 9;

    /** 屏幕签名：截图/手势坐标所在的那块屏幕。 */
    public static final class Screen {
        public final int width, height, rotation, insetLeft, insetTop, insetRight, insetBottom;

        public Screen(int width, int height, int rotation, int insetLeft, int insetTop, int insetRight, int insetBottom) {
            this.width = width;
            this.height = height;
            this.rotation = rotation;
            this.insetLeft = insetLeft;
            this.insetTop = insetTop;
            this.insetRight = insetRight;
            this.insetBottom = insetBottom;
        }

        public String key() {
            return width + "x" + height + "@" + rotation + "/" + insetLeft + "," + insetTop + "," + insetRight + "," + insetBottom;
        }

        @Override
        public boolean equals(Object o) {
            return o instanceof Screen && ((Screen) o).key().equals(key());
        }

        @Override
        public int hashCode() {
            return key().hashCode();
        }

        /** 用人话说哪里变了。 */
        public String diff(Screen now) {
            if (width != now.width || height != now.height) return "屏幕尺寸从 " + width + "×" + height + " 变成了 " + now.width + "×" + now.height;
            if (rotation != now.rotation) return "屏幕方向变了";
            return "系统栏/刘海边距变了";
        }
    }

    // ---------- 编辑状态机 ----------

    private final Screen screen;
    private final float[] xs = new float[COUNT];
    private final float[] ys = new float[COUNT];
    private final boolean[] set = new boolean[COUNT];
    private final PadFinder.Source[] src = new PadFinder.Source[COUNT];
    private final ArrayList<float[]> undo = new ArrayList<>();
    private final ArrayList<float[]> redo = new ArrayList<>();
    private int selected = -1;
    private boolean confirmArmed;

    public Calibration(Screen screen) {
        this.screen = screen;
    }

    public Screen screen() {
        return screen;
    }

    /** 用自动识别的建议点预填，之后可以拖动修正。 */
    public void prefill(PadFinder.Dot[] dots) {
        if (dots == null) return;
        push();
        for (PadFinder.Dot d : dots) {
            int i = indexOf(d.midi);
            if (i < 0) continue;
            xs[i] = d.x;
            ys[i] = d.y;
            set[i] = true;
            src[i] = d.source;
        }
    }

    /** 下一个要点的键（按顺序第一个空位）；九个都有了返回 -1。 */
    public int next() {
        for (int i = 0; i < COUNT; i++) if (!set[i]) return i;
        return -1;
    }

    public int count() {
        int n = 0;
        for (boolean b : set) if (b) n++;
        return n;
    }

    public boolean has(int i) { return set[i]; }
    public float x(int i) { return xs[i]; }
    public float y(int i) { return ys[i]; }
    public PadFinder.Source source(int i) { return src[i]; }
    public int selected() { return selected; }

    /**
     * 用户点了一下屏幕。若点在已有点附近，选中它（之后拖动就改它）；否则把它放到下一个空位。
     * 返回 null 表示接受；否则是拒绝的原因（界面提示，不改状态）。
     */
    public String tap(float x, float y, float grabRadius) {
        String bad = outOfBounds(x, y);
        if (bad != null) return bad;
        int hit = nearest(x, y, grabRadius);
        if (hit >= 0) {
            selected = hit;
            return null;
        }
        int i = next();
        if (i < 0) return "九个点都放好了。拖动某个点可以微调，或者点确认";
        String close = tooClose(-1, x, y, grabRadius);
        if (close != null) return close;
        push();
        xs[i] = x;
        ys[i] = y;
        set[i] = true;
        src[i] = PadFinder.Source.MANUAL;
        selected = -1;
        return null;
    }

    /** 拖动当前选中的点。开始拖动时调用 beginMove 记一次撤销点。 */
    public void beginMove() {
        if (selected >= 0) push();
    }

    public String moveSelected(float x, float y) {
        if (selected < 0) return "先点中一个点";
        String bad = outOfBounds(x, y);
        if (bad != null) return bad;
        xs[selected] = x;
        ys[selected] = y;
        src[selected] = PadFinder.Source.MANUAL;
        confirmArmed = false;
        return null;
    }

    public void endMove() {
        selected = -1;
    }

    public boolean canUndo() { return !undo.isEmpty(); }
    public boolean canRedo() { return !redo.isEmpty(); }

    public boolean undo() {
        confirmArmed = false;
        if (undo.isEmpty()) return false;
        redo.add(snapshot());
        restore(undo.remove(undo.size() - 1));
        selected = -1;
        return true;
    }

    public boolean redo() {
        confirmArmed = false;
        if (redo.isEmpty()) return false;
        undo.add(snapshot());
        restore(redo.remove(redo.size() - 1));
        selected = -1;
        return true;
    }

    public void clear() {
        push();
        for (int i = 0; i < COUNT; i++) set[i] = false;
        selected = -1;
    }

    /**
     * 确认前的布局校验。返回 null 表示可以用；否则是不能用的原因。
     * minGap：两个点之间至少要隔多少像素（太近点下去会按错键）。
     */
    public String validate(float minGap) {
        if (count() < COUNT) return "还差 " + (COUNT - count()) + " 个点（下一个是 " + PadFinder.NAMES[next()] + "）";
        for (int i = 0; i < COUNT; i++) {
            String bad = outOfBounds(xs[i], ys[i]);
            if (bad != null) return PadFinder.NAMES[i] + "：" + bad;
        }
        for (int i = 0; i < COUNT; i++) {
            for (int j = i + 1; j < COUNT; j++) {
                if (Math.hypot(xs[i] - xs[j], ys[i] - ys[j]) < minGap) {
                    return PadFinder.NAMES[i] + " 和 " + PadFinder.NAMES[j] + " 离得太近";
                }
            }
        }
        // 中排五个从左到右，大致一条线、间距均匀。
        for (int i = 4; i <= 7; i++) {
            if (xs[i] <= xs[i - 1]) return "中排要从左到右点：3 4 5 6 7";
        }
        double gap = (xs[7] - xs[3]) / 4.0;
        for (int i = 4; i <= 7; i++) {
            double g = xs[i] - xs[i - 1];
            if (g < gap * 0.5 || g > gap * 1.6) return "中排间距差太多，看看是不是点错了键";
        }
        double midY = (ys[3] + ys[4] + ys[5] + ys[6] + ys[7]) / 5.0;
        for (int i = 3; i <= 7; i++) {
            if (Math.abs(ys[i] - midY) > gap * 0.5) return "中排五个不在一条线上";
        }
        for (int i = 1; i <= 2; i++) {
            if (xs[i] <= xs[i - 1]) return "上排要从左到右点：1̇ 2̇ 3̇";
        }
        for (int i = 0; i <= 2; i++) {
            if (ys[i] >= midY - gap * 0.3) return "上排（1̇ 2̇ 3̇）要在中排上面";
            if (Math.abs(xs[i] - xs[i + 4]) > gap * 0.6) return PadFinder.NAMES[i] + " 应该大致在 " + PadFinder.NAMES[i + 4] + " 正上方";
        }
        if (ys[8] <= midY + gap * 0.3) return "6̣ 要在中排下面";
        if (Math.abs(xs[8] - xs[5]) > gap * 0.6) return "6̣ 应该大致在 5 正下方";
        return null;
    }

    /** 还没被用户看过/拖过的近似点和推断点个数。 */
    public int unreviewed() {
        int n = 0;
        for (int i = 0; i < COUNT; i++) {
            if (set[i] && (src[i] == PadFinder.Source.APPROX || src[i] == PadFinder.Source.INFERRED)) n++;
        }
        return n;
    }

    /**
     * 用户按「开始」。先做九点布局校验；若仍有近似/推断点没调整，第一次只提示并「上膛」，
     * 必须再按一次才算显式确认。中间任何编辑都会撤销上膛。返回 null 表示接受。
     */
    public String confirm(float minGap) {
        String bad = validate(minGap);
        if (bad != null) {
            confirmArmed = false;
            return bad;
        }
        int n = unreviewed();
        if (n > 0 && !confirmArmed) {
            confirmArmed = true;
            return "还有 " + n + " 个近似/推断点（橙/黄虚线）没调整。确认它们都压在键中心，再按一次「开始」";
        }
        confirmArmed = false;
        return null;
    }

    public PadFinder.Dot[] toDots() {
        PadFinder.Dot[] out = new PadFinder.Dot[count()];
        int k = 0;
        for (int i = 0; i < COUNT; i++) {
            if (set[i]) out[k++] = new PadFinder.Dot(Math.round(xs[i]), Math.round(ys[i]), PadFinder.MIDI[i],
                src[i] == null ? PadFinder.Source.MANUAL : src[i]);
        }
        return out;
    }

    // ---------- 保存 / 读回 ----------

    /** 存成一行文本：v1|屏幕签名|x,y;x,y;...（九个，按 NAMES 顺序）。 */
    public String serialize() {
        StringBuilder sb = new StringBuilder("v1|").append(screen.key()).append('|');
        for (int i = 0; i < COUNT; i++) {
            if (i > 0) sb.append(';');
            sb.append(String.format(Locale.ROOT, "%.1f,%.1f", xs[i], ys[i]));
        }
        return sb.toString();
    }

    /** 读回结果：dots 非空才可用；否则 reason 说明为什么失效。 */
    public static final class Loaded {
        public final PadFinder.Dot[] dots;
        public final String reason;

        Loaded(PadFinder.Dot[] dots, String reason) {
            this.dots = dots;
            this.reason = reason;
        }
    }

    public static Loaded load(String text, Screen now, float minGap) {
        if (text == null || text.isEmpty()) return new Loaded(null, "还没有保存过校准");
        String[] parts = text.split("\\|");
        if (parts.length != 3 || !"v1".equals(parts[0])) return new Loaded(null, "保存的校准格式不对，请重新校准");
        Screen saved = parseScreen(parts[1]);
        if (saved == null) return new Loaded(null, "保存的校准格式不对，请重新校准");
        if (!saved.equals(now)) return new Loaded(null, "上次校准已失效：" + saved.diff(now) + "。请重新识别或校准");
        String[] pts = parts[2].split(";");
        if (pts.length != COUNT) return new Loaded(null, "保存的校准点数不对，请重新校准");
        Calibration c = new Calibration(now);
        try {
            for (int i = 0; i < COUNT; i++) {
                String[] xy = pts[i].split(",");
                c.xs[i] = Float.parseFloat(xy[0]);
                c.ys[i] = Float.parseFloat(xy[1]);
                c.set[i] = true;
                c.src[i] = PadFinder.Source.MANUAL;
            }
        } catch (RuntimeException ex) {
            return new Loaded(null, "保存的校准读不出来，请重新校准");
        }
        String bad = c.validate(minGap);
        if (bad != null) return new Loaded(null, "保存的校准不合格：" + bad);
        return new Loaded(c.toDots(), null);
    }

    private static Screen parseScreen(String key) {
        try {
            String[] a = key.split("@");
            String[] wh = a[0].split("x");
            String[] b = a[1].split("/");
            String[] ins = b[1].split(",");
            return new Screen(Integer.parseInt(wh[0]), Integer.parseInt(wh[1]), Integer.parseInt(b[0]),
                Integer.parseInt(ins[0]), Integer.parseInt(ins[1]), Integer.parseInt(ins[2]), Integer.parseInt(ins[3]));
        } catch (RuntimeException ex) {
            return null;
        }
    }

    // ---------- 内部 ----------

    private String outOfBounds(float x, float y) {
        if (x < 0 || y < 0 || x >= screen.width || y >= screen.height) return "点到屏幕外了";
        return null;
    }

    private String tooClose(int except, float x, float y, float minGap) {
        for (int i = 0; i < COUNT; i++) {
            if (i == except || !set[i]) continue;
            if (Math.hypot(xs[i] - x, ys[i] - y) < minGap) return "离 " + PadFinder.NAMES[i] + " 太近了";
        }
        return null;
    }

    private int nearest(float x, float y, float radius) {
        int best = -1;
        double bestD = radius;
        for (int i = 0; i < COUNT; i++) {
            if (!set[i]) continue;
            double d = Math.hypot(xs[i] - x, ys[i] - y);
            if (d < bestD) { bestD = d; best = i; }
        }
        return best;
    }

    static int indexOf(int midi) {
        for (int i = 0; i < COUNT; i++) if (PadFinder.MIDI[i] == midi) return i;
        return -1;
    }

    private void push() {
        confirmArmed = false;
        undo.add(snapshot());
        redo.clear();
    }

    private float[] snapshot() {
        float[] s = new float[COUNT * 4];
        for (int i = 0; i < COUNT; i++) {
            s[i * 4] = xs[i];
            s[i * 4 + 1] = ys[i];
            s[i * 4 + 2] = set[i] ? 1 : 0;
            s[i * 4 + 3] = src[i] == null ? -1 : src[i].ordinal();
        }
        return s;
    }

    private void restore(float[] s) {
        for (int i = 0; i < COUNT; i++) {
            xs[i] = s[i * 4];
            ys[i] = s[i * 4 + 1];
            set[i] = s[i * 4 + 2] != 0;
            int o = (int) s[i * 4 + 3];
            src[i] = o < 0 ? null : PadFinder.Source.values()[o];
        }
    }
}
