package vip.rocom.handpan;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.util.Random;

import org.junit.Test;

public class PadFinderTest {
    private static final int W = 400;
    private static final int H = 240;
    private static final int CREAM = 0xFFF4E7D2;
    private static final int BG = 0xFF241C33;

    @Test
    public void findsNineKeysAndIgnoresSmallerAndYellow() {
        int[] px = scene(true);
        disk(px, 330, 40, 4, 0xFFFFFFFF);
        disk(px, 360, 200, 16, 0xFFFFD84A);
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertTrue(r.message + " | " + r.detail, r.ok);
        assertEquals(PadFinder.Status.OK, r.status);
        assertStandard(r, 0, 0);
        assertNull(near(r, 330, 40, 8));
        for (PadFinder.Dot d : r.dots) assertEquals(PadFinder.Source.DETECTED, d.source);
    }

    @Test
    public void bridgesADigitGapInTheBottomKey() {
        int[] px = scene(true);
        for (int y = 170 - 16; y <= 170 + 16; y++) for (int x = 138; x <= 142; x++) px[y * W + x] = BG;
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertTrue(r.message, r.ok);
        assertEquals(45, near(r, 140, 170, 4).midi);
    }

    /** 以前多一个同样大的浅色圆（比如右下角录屏悬浮钮）就整体失败；现在应该无视它。 */
    @Test
    public void ignoresAFakeCircleInTheBottomRightCorner() {
        int[] px = scene(true);
        disk(px, 370, 210, 16, CREAM);
        disk(px, 330, 30, 16, CREAM);
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertTrue(r.message + " | " + r.detail, r.ok);
        assertStandard(r, 0, 0);
        assertNull(near(r, 370, 210, 10));
    }

    @Test
    public void excludeRectDropsOwnOverlay() {
        int[] px = scene(true);
        // 一个和键一样大的浅色圆贴着中排右侧，正好落在「第六个」位置上，会让中排变成 6 个。
        disk(px, 290, 120, 16, CREAM);
        PadFinder.Result plain = PadFinder.find(px, W, H);
        PadFinder.Options opt = new PadFinder.Options(new PadFinder.Rect[] {new PadFinder.Rect(270, 100, 310, 140)}, 0);
        PadFinder.Result r = PadFinder.find(px, W, H, opt);
        assertTrue(r.message + " | " + r.detail, r.ok);
        assertStandard(r, 0, 0);
        boolean flagged = false;
        for (PadFinder.Candidate c : r.candidates) if ("在排除区".equals(c.why)) flagged = true;
        assertTrue(flagged);
        assertNotNull(plain.message);
    }

    @Test
    public void missingKeyGivesPartialSuggestionNotOk() {
        int[] px = scene(false);
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertFalse(r.ok);
        assertEquals(PadFinder.Status.PARTIAL, r.status);
        assertEquals(0, r.dots.length);
        assertEquals(9, r.suggestion.length);
        PadFinder.Dot inferred = near(r.suggestion, 240, 120, 4);
        assertNotNull(r.detail, inferred);
        assertEquals(59, inferred.midi);
        assertEquals(PadFinder.Source.INFERRED, inferred.source);
        assertTrue(r.message, r.message.contains("7"));
    }

    @Test
    public void occludedThreeKeysStillSuggestsLayout() {
        int[] px = scene(true);
        // 左上被挡住一大块（比如别的悬浮窗）。
        for (int y = 40; y < 140; y++) for (int x = 20; x < 115; x++) px[y * W + x] = 0xFF101010;
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertFalse(r.ok);
        assertEquals(r.message + " | " + r.detail, PadFinder.Status.PARTIAL, r.status);
        assertNotNull(near(r.suggestion, 40, 120, 5));
        assertNotNull(near(r.suggestion, 90, 70, 5));
    }

    @Test
    public void rejectsAShiftedTopRow() {
        int[] px = base();
        int[][] pts = {{130, 70}, {180, 70}, {230, 70}, {40, 120}, {90, 120}, {140, 120}, {190, 120}, {240, 120}, {140, 170}};
        for (int[] p : pts) disk(px, p[0], p[1], 16, CREAM);
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertFalse(r.ok);
    }

    @Test
    public void toleratesNoise() {
        int[] px = scene(true);
        Random rnd = new Random(7);
        for (int i = 0; i < px.length; i++) {
            int c = px[i];
            int n = rnd.nextInt(41) - 20;
            int rr = clamp(((c >> 16) & 255) + n), gg = clamp(((c >> 8) & 255) + n), bb = clamp((c & 255) + n);
            px[i] = 0xFF000000 | (rr << 16) | (gg << 8) | bb;
        }
        // 再撒一些小亮斑。
        for (int i = 0; i < 40; i++) disk(px, rnd.nextInt(W), rnd.nextInt(H), 2, 0xFFFFFFFF);
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertTrue(r.message + " | " + r.detail, r.ok);
        assertStandard(r, 0, 0);
    }

    @Test
    public void busyBackgroundWithCreamBlobsOfOtherSizes() {
        int[] px = scene(true);
        // 以前用中位数挑大小，背景里一堆大一号/小一号的浅色块会把真键挤掉。
        Random rnd = new Random(3);
        for (int i = 0; i < 14; i++) {
            int x = 280 + rnd.nextInt(100);
            int y = 20 + rnd.nextInt(200);
            disk(px, x, y, 7 + rnd.nextInt(3), CREAM);
        }
        disk(px, 330, 200, 28, CREAM);
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertTrue(r.message + " | " + r.detail, r.ok);
        assertStandard(r, 0, 0);
    }

    /** 背景浅色大块紧贴着键（只隔一圈深色描边）：膨胀会把它们粘成一团，第二遍细连通要能分开。 */
    @Test
    public void separatesKeyFromTouchingBackgroundBlobByOutline() {
        int[] px = base();
        int[][] pts = {{90, 70}, {140, 70}, {190, 70}, {40, 120}, {90, 120}, {140, 120}, {190, 120}, {240, 120}, {140, 170}};
        disk(px, 262, 70, 30, CREAM); // 贴着 3̇ 和 7 的浅色装饰
        for (int[] p : pts) { disk(px, p[0], p[1], 18, 0xFF3A2A20); disk(px, p[0], p[1], 16, CREAM); }
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertTrue(r.message + " | " + r.detail, r.ok);
        assertStandard(r, 0, 0);
    }

    /** 实图 overlay.jpg 的情形：浅灰提示卡片直接压在中排下半和下键上（没有描边隔开），不能当认准，也不能整体失败。 */
    @Test
    public void toastTouchingKeysGivesPartialWithCoresNotOk() {
        int[] px = scene(true);
        for (int y = 126; y < 150; y++) for (int x = 65; x < 215; x++) px[y * W + x] = 0xFFF0F0F0;
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertFalse(r.message + " | " + r.detail, r.ok);
        assertEquals(r.message + " | " + r.detail, PadFinder.Status.PARTIAL, r.status);
        assertEquals(9, r.suggestion.length);
        assertNotNull(near(r.suggestion, 140, 170, 12));
        assertNotNull(near(r.suggestion, 90, 70, 3));
        int approx = 0;
        for (PadFinder.Dot d : r.suggestion) if (d.source == PadFinder.Source.APPROX) approx++;
        assertTrue("core matches must be APPROX, not DETECTED: " + r.detail, approx > 0);
        assertEquals(PadFinder.Source.DETECTED, near(r.suggestion, 90, 70, 3).source);
        // 映射回屏幕像素后置信度不丢。
        int approxMapped = 0;
        for (PadFinder.Dot d : r.map(2f, 2f).suggestion) if (d.source == PadFinder.Source.APPROX) approxMapped++;
        assertEquals(approx, approxMapped);
    }

    @Test
    public void brightBackgroundKeysWithoutContrastAreNotInvented() {
        int[] px = new int[W * H];
        for (int i = 0; i < px.length; i++) px[i] = 0xFFF8EEDC; // 整屏浅色
        PadFinder.Result r = PadFinder.find(px, W, H);
        assertFalse(r.ok);
        assertEquals(PadFinder.Status.FAIL, r.status);
    }

    @Test
    public void handlesScaleAndSmallRotation() {
        int w = 800, h = 480;
        int[] px = new int[w * h];
        for (int i = 0; i < px.length; i++) px[i] = BG;
        double ang = Math.toRadians(6);
        double cx = 400, cy = 240, g = 90;
        int[][] model = {{-1, -1}, {0, -1}, {1, -1}, {-2, 0}, {-1, 0}, {0, 0}, {1, 0}, {2, 0}, {0, 1}};
        int[] want = {60, 62, 64, 52, 53, 55, 57, 59, 45};
        double[][] at = new double[9][2];
        for (int i = 0; i < 9; i++) {
            double mx = model[i][0] * g, my = model[i][1] * g;
            at[i][0] = cx + mx * Math.cos(ang) - my * Math.sin(ang);
            at[i][1] = cy + mx * Math.sin(ang) + my * Math.cos(ang);
            disk(px, w, h, (int) Math.round(at[i][0]), (int) Math.round(at[i][1]), 30, CREAM);
        }
        PadFinder.Result r = PadFinder.find(px, w, h);
        assertTrue(r.message + " | " + r.detail, r.ok);
        for (int i = 0; i < 9; i++) {
            PadFinder.Dot d = near(r.dots, (int) Math.round(at[i][0]), (int) Math.round(at[i][1]), 4);
            assertNotNull("missing " + want[i], d);
            assertEquals(want[i], d.midi);
        }
    }

    @Test
    public void twoEqualLayoutsAreAmbiguous() {
        int w = 640, h = 240;
        int[] px = new int[w * h];
        for (int i = 0; i < px.length; i++) px[i] = BG;
        for (int off : new int[] {0, 320}) {
            int[][] pts = {{90, 70}, {140, 70}, {190, 70}, {40, 120}, {90, 120}, {140, 120}, {190, 120}, {240, 120}, {140, 170}};
            for (int[] p : pts) disk(px, w, h, p[0] + off, p[1], 16, CREAM);
        }
        PadFinder.Result r = PadFinder.find(px, w, h);
        assertFalse(r.ok);
        assertEquals(r.detail, PadFinder.Status.AMBIGUOUS, r.status);
    }

    @Test
    public void mapScalesBackToScreenPixels() {
        PadFinder.Result r = PadFinder.find(scene(true), W, H).map(2f, 3f);
        assertTrue(r.ok);
        PadFinder.Dot top = near(r, 180, 210, 6);
        assertNotNull(top);
        assertEquals(60, top.midi);
        assertEquals(9, r.suggestion.length);
    }

    @Test
    public void optionsScaleToAnalysisPixels() {
        PadFinder.Options o = new PadFinder.Options(new PadFinder.Rect[] {new PadFinder.Rect(1000, 500, 1200, 700)}, 0.01);
        PadFinder.Options s = o.scale(0.5, 0.5);
        assertEquals(500, s.exclude[0].left);
        assertEquals(350, s.exclude[0].bottom);
    }

    // ---------- helpers ----------

    private static void assertStandard(PadFinder.Result r, int ox, int oy) {
        int[][] pts = {{90, 70, 60}, {140, 70, 62}, {190, 70, 64}, {40, 120, 52}, {90, 120, 53},
            {140, 120, 55}, {190, 120, 57}, {240, 120, 59}, {140, 170, 45}};
        assertEquals(9, r.dots.length);
        for (int[] p : pts) {
            PadFinder.Dot d = near(r, p[0] + ox, p[1] + oy, 3);
            assertNotNull(r.message + " missing " + p[2], d);
            assertEquals(p[2], d.midi);
        }
    }

    private static int clamp(int v) { return Math.max(0, Math.min(255, v)); }

    private static PadFinder.Dot near(PadFinder.Result r, int x, int y, int tol) {
        return near(r.dots, x, y, tol);
    }

    private static PadFinder.Dot near(PadFinder.Dot[] dots, int x, int y, int tol) {
        for (PadFinder.Dot d : dots) if (Math.abs(d.x - x) <= tol && Math.abs(d.y - y) <= tol) return d;
        return null;
    }

    static int[] scene(boolean rightmostMiddle) {
        int[] px = base();
        disk(px, 90, 70, 16, CREAM);
        disk(px, 140, 70, 16, CREAM);
        disk(px, 190, 70, 16, CREAM);
        disk(px, 40, 120, 16, CREAM);
        disk(px, 90, 120, 16, CREAM);
        disk(px, 140, 120, 16, CREAM);
        disk(px, 190, 120, 16, CREAM);
        if (rightmostMiddle) disk(px, 240, 120, 16, CREAM);
        disk(px, 140, 170, 16, CREAM);
        return px;
    }

    private static int[] base() {
        int[] px = new int[W * H];
        for (int i = 0; i < px.length; i++) px[i] = BG;
        return px;
    }

    private static void disk(int[] px, int cx, int cy, int rad, int color) {
        disk(px, W, H, cx, cy, rad, color);
    }

    static void disk(int[] px, int w, int h, int cx, int cy, int rad, int color) {
        int r2 = rad * rad;
        for (int y = Math.max(0, cy - rad); y <= Math.min(h - 1, cy + rad); y++) {
            for (int x = Math.max(0, cx - rad); x <= Math.min(w - 1, cx + rad); x++) {
                int dx = x - cx, dy = y - cy;
                if (dx * dx + dy * dy <= r2) px[y * w + x] = color;
            }
        }
    }
}
