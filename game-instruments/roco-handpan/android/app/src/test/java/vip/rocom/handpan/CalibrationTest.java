package vip.rocom.handpan;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class CalibrationTest {
    private static final Calibration.Screen S = new Calibration.Screen(2400, 1080, 1, 0, 0, 0, 0);
    // 按 NAMES 顺序：1̇ 2̇ 3̇ / 3 4 5 6 7 / 6̣
    private static final float[][] GOOD = {{1100, 400}, {1300, 400}, {1500, 400},
        {900, 600}, {1100, 600}, {1300, 600}, {1500, 600}, {1700, 600}, {1300, 800}};

    private static Calibration filled() {
        Calibration c = new Calibration(S);
        for (float[] p : GOOD) assertNull(c.tap(p[0], p[1], 40));
        return c;
    }

    @Test
    public void tapsFillInOrderAndValidate() {
        Calibration c = new Calibration(S);
        assertEquals(0, c.next());
        c.tap(1100, 400, 40);
        assertEquals(1, c.next());
        c = filled();
        assertEquals(-1, c.next());
        assertNull(c.validate(60));
        PadFinder.Dot[] dots = c.toDots();
        assertEquals(9, dots.length);
        assertEquals(60, dots[0].midi);
        assertEquals(45, dots[8].midi);
        assertEquals(PadFinder.Source.MANUAL, dots[0].source);
    }

    @Test
    public void undoRedoClear() {
        Calibration c = new Calibration(S);
        c.tap(1100, 400, 40);
        c.tap(1300, 400, 40);
        assertTrue(c.undo());
        assertEquals(1, c.count());
        assertTrue(c.redo());
        assertEquals(2, c.count());
        c.clear();
        assertEquals(0, c.count());
        assertTrue(c.undo());
        assertEquals(2, c.count());
        c.tap(1500, 400, 40);
        assertFalse("new action drops redo", c.canRedo());
    }

    @Test
    public void rejectsOutOfBoundsAndTooClose() {
        Calibration c = new Calibration(S);
        assertNotNull(c.tap(-5, 100, 40));
        assertNotNull(c.tap(2400, 100, 40));
        c.tap(1100, 400, 40);
        // 在抓取半径内：视为选中已有点，不新增。
        assertNull(c.tap(1110, 405, 40));
        assertEquals(1, c.count());
        assertEquals(0, c.selected());
    }

    @Test
    public void dragAdjustsSuggestionAndIsUndoable() {
        Calibration c = new Calibration(S);
        PadFinder.Dot[] sug = new PadFinder.Dot[9];
        for (int i = 0; i < 9; i++) sug[i] = new PadFinder.Dot((int) GOOD[i][0], (int) GOOD[i][1], PadFinder.MIDI[i],
            i == 7 ? PadFinder.Source.INFERRED : PadFinder.Source.DETECTED);
        sug[7] = new PadFinder.Dot(1690, 640, 59, PadFinder.Source.INFERRED);
        c.prefill(sug);
        assertEquals(PadFinder.Source.INFERRED, c.source(7));
        assertNull(c.tap(1690, 640, 40));
        assertEquals(7, c.selected());
        c.beginMove();
        assertNull(c.moveSelected(1700, 600));
        c.endMove();
        assertEquals(PadFinder.Source.MANUAL, c.source(7));
        assertNull(c.validate(60));
        c.undo();
        assertEquals(1690f, c.x(7), 0.01);
    }

    @Test
    public void contradictoryLayoutsRejected() {
        Calibration c = new Calibration(S);
        // 中排顺序反了
        float[][] bad = GOOD.clone();
        bad = swap(bad, 3, 7);
        for (float[] p : bad) c.tap(p[0], p[1], 40);
        assertNotNull(c.validate(60));

        Calibration d = new Calibration(S);
        float[][] b2 = copy(GOOD);
        b2[8] = new float[] {1300, 300}; // 6̣ 跑到上面
        for (float[] p : b2) d.tap(p[0], p[1], 40);
        String why = d.validate(60);
        assertNotNull(why);
        assertTrue(why, why.contains("6̣"));

        Calibration e = new Calibration(S);
        for (int i = 0; i < 8; i++) e.tap(GOOD[i][0], GOOD[i][1], 40);
        assertTrue(e.validate(60).contains("还差 1"));
    }

    @Test
    public void saveLoadAndInvalidateOnScreenChange() {
        Calibration c = filled();
        String text = c.serialize();
        Calibration.Loaded ok = Calibration.load(text, S, 60);
        assertNull(ok.reason);
        assertEquals(9, ok.dots.length);
        assertEquals(1100, ok.dots[0].x);

        Calibration.Loaded rotated = Calibration.load(text, new Calibration.Screen(2400, 1080, 3, 0, 0, 0, 0), 60);
        assertNull(rotated.dots);
        assertTrue(rotated.reason, rotated.reason.contains("方向"));
        Calibration.Loaded resized = Calibration.load(text, new Calibration.Screen(1080, 2400, 0, 0, 0, 0, 0), 60);
        assertNull(resized.dots);
        assertTrue(resized.reason.contains("尺寸"));
        Calibration.Loaded insets = Calibration.load(text, new Calibration.Screen(2400, 1080, 1, 90, 0, 0, 0), 60);
        assertNull(insets.dots);
        assertNull(Calibration.load("garbage", S, 60).dots);
        assertNull(Calibration.load(null, S, 60).dots);
    }

    private static float[][] copy(float[][] a) {
        float[][] o = new float[a.length][];
        for (int i = 0; i < a.length; i++) o[i] = a[i].clone();
        return o;
    }

    private static float[][] swap(float[][] a, int i, int j) {
        float[][] o = copy(a);
        float[] t = o[i]; o[i] = o[j]; o[j] = t;
        return o;
    }

    @Test
    public void approxAndInferredNeedExplicitSecondConfirm() {
        Calibration c = new Calibration(S);
        PadFinder.Dot[] sug = new PadFinder.Dot[9];
        for (int i = 0; i < 9; i++) sug[i] = new PadFinder.Dot((int) GOOD[i][0], (int) GOOD[i][1], PadFinder.MIDI[i],
            i == 4 ? PadFinder.Source.APPROX : i == 8 ? PadFinder.Source.INFERRED : PadFinder.Source.DETECTED);
        c.prefill(sug);
        assertEquals(PadFinder.Source.APPROX, c.source(4));
        assertEquals(2, c.unreviewed());
        String first = c.confirm(60);
        assertNotNull("first press must only warn", first);
        assertTrue(first, first.contains("2"));
        // 中间编辑会撤销上膛
        c.tap(GOOD[4][0], GOOD[4][1], 40);
        c.beginMove();
        c.moveSelected(GOOD[4][0] + 3, GOOD[4][1]);
        c.endMove();
        assertEquals(1, c.unreviewed());
        assertNotNull(c.confirm(60));
        assertNull("second press accepts", c.confirm(60));
        // undo 恢复 APPROX 且撤销上膛
        c.undo();
        assertEquals(PadFinder.Source.APPROX, c.source(4));
    }

    @Test
    public void confirmStillValidatesLayout() {
        Calibration c = new Calibration(S);
        for (int i = 0; i < 8; i++) c.tap(GOOD[i][0], GOOD[i][1], 40);
        assertNotNull(c.confirm(60));
        assertNotNull(c.confirm(60));
        PadFinder.Dot[] bad = new PadFinder.Dot[9];
        for (int i = 0; i < 9; i++) bad[i] = new PadFinder.Dot((int) GOOD[i][0], (int) GOOD[i][1], PadFinder.MIDI[i], PadFinder.Source.INFERRED);
        bad[8] = new PadFinder.Dot(1300, 300, 45, PadFinder.Source.INFERRED);
        Calibration d = new Calibration(S);
        d.prefill(bad);
        assertNotNull(d.confirm(60));
        assertNotNull("invalid layout never accepted by pressing twice", d.confirm(60));
    }
}
