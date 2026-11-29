package vip.rocom.handpan;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Locale;

/**
 * 在一张屏幕截图里找游戏手碟的九个浅色圆。
 * 上排三个是 60、62、64（1̇ 2̇ 3̇），中排五个是 52、53、55、57、59（3 4 5 6 7），下面一个是 45（6̣）。
 *
 * <p>做法：先挑出「浅色、够圆、和周围有明暗差」的候选圆，再用 3/5/1 的整体几何去套。
 * 九个点是作为一个整体打分的，所以屏幕角落多出来的浅色圆（录屏悬浮钮、关闭按钮）
 * 只要不在这套几何上就不会被选中；也不会因为多了一个圆就整体失败。
 * 只有九个都真看见、而且没有第二套同样说得通的摆法时才算认准；
 * 看见一部分时给出「建议点位」（标明哪些是推算的），交给手动校准确认，绝不自动开点。
 *
 * <p>不依赖 Android，方便用纯图片做单元测试。截图坐标原样返回，缩放由调用方做。
 */
public final class PadFinder {
    private static final int DILATE = 3;
    private static final int MAX_CANDIDATES = 60;
    /** 九个点的乐理顺序：上排左→右、中排左→右、下一。 */
    public static final int[] MIDI = {60, 62, 64, 52, 53, 55, 57, 59, 45};
    public static final String[] NAMES = {"1̇", "2̇", "3̇", "3", "4", "5", "6", "7", "6̣"};
    /** 每个点在模型里的坐标：p 沿中排方向（以键距为单位，中排最左为 0），q 垂直方向（行号，上 -1 中 0 下 +1）。 */
    private static final int[] MODEL_P = {1, 2, 3, 0, 1, 2, 3, 4, 2};
    private static final int[] MODEL_ROW = {-1, -1, -1, 0, 0, 0, 0, 0, 1};

    private PadFinder() {}

    public enum Status { OK, PARTIAL, AMBIGUOUS, FAIL }

    /**
     * 点位来源/置信度：DETECTED 高置信真看见；APPROX 距离变换核心近似匹配（和浅色块粘连，位置可能偏）；
     * INFERRED 按 3/5/1 布局推算；MANUAL 用户放的或拖过的。
     */
    public enum Source { DETECTED, INFERRED, MANUAL, APPROX }

    public static final class Rect {
        public final int left, top, right, bottom;

        public Rect(int left, int top, int right, int bottom) {
            this.left = left;
            this.top = top;
            this.right = right;
            this.bottom = bottom;
        }

        boolean contains(double x, double y) {
            return x >= left && x < right && y >= top && y < bottom;
        }

        Rect scale(double sx, double sy) {
            return new Rect((int) Math.floor(left * sx), (int) Math.floor(top * sy),
                (int) Math.ceil(right * sx), (int) Math.ceil(bottom * sy));
        }
    }

    /** 调用方告诉识别哪些区域别看（自己的悬浮窗真实边界、系统栏等）。 */
    public static final class Options {
        public final Rect[] exclude;
        /** 离屏幕边缘多近的候选直接不要，按短边比例。 */
        public final double edgeMargin;

        public Options(Rect[] exclude, double edgeMargin) {
            this.exclude = exclude == null ? new Rect[0] : exclude;
            this.edgeMargin = edgeMargin;
        }

        public static Options none() {
            return new Options(new Rect[0], 0.0);
        }

        public Options scale(double sx, double sy) {
            Rect[] out = new Rect[exclude.length];
            for (int i = 0; i < exclude.length; i++) out[i] = exclude[i].scale(sx, sy);
            return new Options(out, edgeMargin);
        }
    }

    public static final class Dot {
        public final int x;
        public final int y;
        public final int midi;
        public final Source source;

        public Dot(int x, int y, int midi) {
            this(x, y, midi, Source.DETECTED);
        }

        public Dot(int x, int y, int midi, Source source) {
            this.x = x;
            this.y = y;
            this.midi = midi;
            this.source = source;
        }
    }

    /** 一个候选浅色圆。why 为空表示进了几何匹配；否则写明为什么被扔掉。 */
    public static final class Candidate {
        public final int x;
        public final int y;
        public final double diam;
        public final double round;
        public final double contrast;
        public final String why;
        /** 距离变换找到的内切圆核心：直径偏小（数字镂空/被卡片挤压），匹配时放宽大小下限。 */
        public final boolean core;

        Candidate(int x, int y, double diam, double round, double contrast, String why) {
            this(x, y, diam, round, contrast, why, false);
        }

        Candidate(int x, int y, double diam, double round, double contrast, String why, boolean core) {
            this.core = core;
            this.x = x;
            this.y = y;
            this.diam = diam;
            this.round = round;
            this.contrast = contrast;
            this.why = why;
        }

        Candidate scaled(double sx, double sy) {
            return new Candidate((int) Math.round(x * sx), (int) Math.round(y * sy),
                diam * (sx + sy) / 2.0, round, contrast, why, core);
        }
    }

    public static final class Result {
        public final boolean ok;
        public final Status status;
        public final String message;
        public final int seen;
        /** ok 时是九个点；PARTIAL/AMBIGUOUS 时为空，建议点位在 suggestion。 */
        public final Dot[] dots;
        /** 给手动校准用的九个建议点（含推算点），可能为空。 */
        public final Dot[] suggestion;
        public final Candidate[] candidates;
        public final double score;
        public final double gap;
        public final String detail;

        Result(Status status, String message, int seen, Dot[] dots, Dot[] suggestion,
               Candidate[] candidates, double score, double gap, String detail) {
            this.ok = status == Status.OK;
            this.status = status;
            this.message = message;
            this.seen = seen;
            this.dots = dots;
            this.suggestion = suggestion;
            this.candidates = candidates;
            this.score = score;
            this.gap = gap;
            this.detail = detail;
        }

        public static Result fail(String message, int seen) {
            return new Result(Status.FAIL, message, seen, new Dot[0], new Dot[0], new Candidate[0], 0, 0, message);
        }

        public Result map(float sx, float sy) {
            Candidate[] cs = new Candidate[candidates.length];
            for (int i = 0; i < cs.length; i++) cs[i] = candidates[i].scaled(sx, sy);
            return new Result(status, message, seen, mapDots(dots, sx, sy), mapDots(suggestion, sx, sy),
                cs, score, gap * (sx + sy) / 2.0, detail);
        }

        private static Dot[] mapDots(Dot[] in, float sx, float sy) {
            Dot[] out = new Dot[in.length];
            for (int i = 0; i < in.length; i++) {
                out[i] = new Dot(Math.round(in[i].x * sx), Math.round(in[i].y * sy), in[i].midi, in[i].source);
            }
            return out;
        }
    }

    public static Result find(int[] argb, int w, int h) {
        return find(argb, w, h, Options.none());
    }

    public static Result find(int[] argb, int w, int h, Options opt) {
        if (argb == null || w < 16 || h < 16 || argb.length < w * h) {
            return Result.fail("画面太小，看不清点", 0);
        }
        if (opt == null) opt = Options.none();
        byte[] mask = new byte[w * h];
        int cream = 0;
        for (int i = 0; i < w * h; i++) {
            if (isCream(argb[i])) {
                mask[i] = 1;
                cream++;
            }
        }
        if (cream < 30) return Result.fail("没有看见浅色圆点。确认手碟界面已经打开、没有被挡住", 0);
        double creamShare = cream / (double) (w * h);

        // 两遍连通：膨胀 3 能把数字镂空、细缝连回一个圆；但背景很花时，键会和贴着它的浅色装饰粘成一大块。
        // 第二遍几乎不膨胀，靠键自带的深色描边把它们分开。两遍的候选合并去重。
        ArrayList<Candidate> all = components(argb, mask, dilate(mask, w, h, DILATE), w, h, opt);
        ArrayList<Candidate> tight = components(argb, mask, dilate(mask, w, h, 1), w, h, opt);
        tight.addAll(components(argb, mask, mask, w, h, opt));
        for (Candidate c : tight) {
            boolean dup = false;
            for (Candidate o : all) {
                if ((o.why == null || c.why != null) && Math.hypot(o.x - c.x, o.y - c.y) < Math.max(o.diam, c.diam) * 0.35) {
                    dup = true;
                    break;
                }
            }
            if (!dup) all.add(c);
        }
        // 第四遍：键和浅色的系统提示卡片/文字框直接相贴（实图里键没有深色描边），连通会粘成一大块。
        // 用距离变换找「圆形核心」：闭运算补上数字镂空后，局部最大的内切圆就是一个键的候选。
        for (Candidate c : diskCores(argb, mask, w, h, opt)) {
            boolean dup = false;
            for (Candidate o : all) {
                if (o.why == null && Math.hypot(o.x - c.x, o.y - c.y) < Math.max(o.diam, c.diam) * 0.35) {
                    dup = true;
                    break;
                }
            }
            if (!dup) all.add(c);
        }
        if (all.size() > 400) all = new ArrayList<>(all.subList(0, 400));
        ArrayList<Candidate> good = new ArrayList<>();
        for (Candidate c : all) if (c.why == null) good.add(c);
        // 背景很花时候选很多，只留最像键的那一批，免得组合爆炸。
        good.sort((a, b) -> Double.compare(quality(b), quality(a)));
        if (good.size() > MAX_CANDIDATES) {
            for (int i = MAX_CANDIDATES; i < good.size(); i++) {
                Candidate c = good.get(i);
                all.set(all.indexOf(c), new Candidate(c.x, c.y, c.diam, c.round, c.contrast, "候选太多，排名靠后"));
            }
            good = new ArrayList<>(good.subList(0, MAX_CANDIDATES));
        }
        Candidate[] cands = all.toArray(new Candidate[0]);
        String bg = creamShare > 0.25 ? "；背景浅色面积 " + pct(creamShare) + "，偏亮偏花" : "";
        if (good.size() < 3) {
            return new Result(Status.FAIL, "只看见 " + good.size() + " 个像键的圆" + bg + "。可以重试或手动校准",
                good.size(), new Dot[0], new Dot[0], cands, 0, 0, summary(all));
        }

        Fit best = null;
        Fit second = null;
        Candidate[] g = good.toArray(new Candidate[0]);
        for (int a = 0; a < g.length; a++) {
            for (int b = 0; b < g.length; b++) {
                if (a == b) continue;
                Candidate ca = g[a];
                Candidate cb = g[b];
                if (ca.core || cb.core) continue;
                double dx = cb.x - ca.x;
                double dy = cb.y - ca.y;
                if (dx <= 0) continue;
                double d = (ca.diam + cb.diam) / 2.0;
                double ratio = ca.diam / cb.diam;
                if (ratio < 0.75 || ratio > 1.33) continue;
                if (Math.abs(dy) > dx * 0.27) continue; // 最多约 15° 倾斜
                double len = Math.hypot(dx, dy);
                // 两个候选可以是中排相隔 m 格的键（中间几个被挡住/没认出时也能起算）。
                for (int m = 1; m <= 4; m++) {
                    double ux = dx / m, uy = dy / m, step = len / m;
                    if (step < d * 1.05 || step > d * 4.5) continue;
                    for (int k = 0; k + m <= 4; k++) {
                        Fit fit = fitModel(g, ca.x - k * ux, ca.y - k * uy, ux, uy, d);
                        if (fit == null) continue;
                        if (best == null || fit.better(best)) {
                            if (best != null && !best.same(fit)) second = best;
                            best = fit;
                        } else if (!best.same(fit) && (second == null || fit.better(second))) {
                            second = fit;
                        }
                    }
                }
            }
        }
        if (best == null) {
            return new Result(Status.FAIL, "看见 " + good.size() + " 个浅色圆，但排不成上三、中五、下一" + bg
                + "。可以重试或手动校准", good.size(), new Dot[0], new Dot[0], cands, 0, 0, summary(all));
        }
        Dot[] dots = best.dots();
        String detail = String.format(Locale.ROOT, "候选 %d（扔掉 %d），最佳套上 %d/9，得分 %.2f，键距 %.1fpx%s；%s",
            good.size(), all.size() - good.size(), best.matched, best.score, best.gap,
            second == null ? "" : String.format(Locale.ROOT, "，次佳 %d/9 得分 %.2f", second.matched, second.score),
            summary(all));
        if (best.matched == 9 && second != null && second.matched == 9 && second.score > best.score - 0.6) {
            return new Result(Status.AMBIGUOUS, "画面里有两套都像九个键的摆法，分不清。请手动校准", 9,
                new Dot[0], dots, cands, best.score, best.gap, detail);
        }
        // 用距离变换核心对上的键，位置可能偏（被卡片挤压/数字镂空），只能当建议，不算认准。
        if (best.matched == 9 && best.residual < 0.22 && best.coreMatched == 0) {
            return new Result(Status.OK, "认出九个点", 9, dots, dots, cands, best.score, best.gap, detail);
        }
        if (best.matched >= 6 && best.midMatched >= 3) {
            StringBuilder miss = new StringBuilder();
            for (int i = 0; i < 9; i++) {
                if (best.pick[i] < 0) miss.append(miss.length() == 0 ? "" : " ").append(NAMES[i]);
            }
            String why = best.matched < 9 ? "缺 " + miss + "（被挡住或太花）"
                : best.coreMatched > 0 ? "其中 " + best.coreMatched + " 个和浅色卡片/背景粘连，位置可能偏"
                : "九个点对得不够齐";
            if (best.matched < 9 && best.coreMatched > 0) why += "，另有 " + best.coreMatched + " 个和浅色块粘连、位置可能偏";
            return new Result(Status.PARTIAL, "看见 " + best.matched + "/9 个键，" + why
                + "。已给出建议点位（虚线是推算的），请手动确认", best.matched,
                new Dot[0], dots, cands, best.score, best.gap, detail);
        }
        return new Result(Status.FAIL, "只对上 " + best.matched + "/9 个键" + bg + "。可以重试或手动校准",
            best.matched, new Dot[0], new Dot[0], cands, best.score, best.gap, detail);
    }

    private static final class Fit {
        double ox, oy, ux, uy, nx, ny, gap, tTop, tBot;
        final int[] pick = new int[9];
        final double[] px = new double[9];
        final double[] py = new double[9];
        Candidate[] g;
        int matched;
        int midMatched;
        int coreMatched;
        double score;
        double residual;

        boolean better(Fit o) {
            if (matched != o.matched) return matched > o.matched;
            return score > o.score;
        }

        /** 两套摆法位置基本一样就算同一个解。 */
        boolean same(Fit o) {
            double sum = 0;
            for (int i = 0; i < 9; i++) sum += Math.hypot(px[i] - o.px[i], py[i] - o.py[i]);
            return sum / 9 < gap * 0.3;
        }

        Dot[] dots() {
            Dot[] out = new Dot[9];
            for (int i = 0; i < 9; i++) {
                if (pick[i] >= 0) out[i] = new Dot(g[pick[i]].x, g[pick[i]].y, MIDI[i], g[pick[i]].core ? Source.APPROX : Source.DETECTED);
                else out[i] = new Dot((int) Math.round(px[i]), (int) Math.round(py[i]), MIDI[i], Source.INFERRED);
            }
            return out;
        }
    }

    /** 以中排最左键 (ox,oy)、键距向量 (ux,uy) 去套九个点。上下两行离中排多远从候选里估。 */
    private static Fit fitModel(Candidate[] g, double ox, double oy, double ux, double uy, double d) {
        double gap = Math.hypot(ux, uy);
        // 垂直方向（屏幕向下为正）。
        double nx = -uy / gap;
        double ny = ux / gap;
        double tol = Math.max(2.5, gap * 0.3);
        double tTop = rowOffset(g, ox, oy, ux, uy, nx, ny, gap, d, new int[] {1, 2, 3}, -1);
        double tBot = rowOffset(g, ox, oy, ux, uy, nx, ny, gap, d, new int[] {2}, 1);
        boolean topSeen = !Double.isNaN(tTop);
        boolean botSeen = !Double.isNaN(tBot);
        if (!topSeen && !botSeen) { tTop = gap; tBot = gap; }
        else if (!topSeen) tTop = tBot;
        else if (!botSeen) tBot = tTop;
        Fit fit = new Fit();
        fit.g = g;
        fit.ox = ox; fit.oy = oy; fit.ux = ux; fit.uy = uy; fit.nx = nx; fit.ny = ny;
        fit.gap = gap; fit.tTop = tTop; fit.tBot = tBot;
        boolean[] used = new boolean[g.length];
        double sumErr = 0;
        for (int i = 0; i < 9; i++) {
            double off = MODEL_ROW[i] < 0 ? -tTop : MODEL_ROW[i] > 0 ? tBot : 0;
            double x = ox + MODEL_P[i] * ux + off * nx;
            double y = oy + MODEL_P[i] * uy + off * ny;
            fit.px[i] = x;
            fit.py[i] = y;
            int pick = -1;
            double bestDist = tol;
            for (int c = 0; c < g.length; c++) {
                if (used[c]) continue;
                if (!sizeOk(g[c], d)) continue;
                double dist = Math.hypot(g[c].x - x, g[c].y - y);
                if (dist < bestDist) { bestDist = dist; pick = c; }
            }
            fit.pick[i] = pick;
            if (pick >= 0) {
                used[pick] = true;
                fit.matched++;
                if (MODEL_ROW[i] == 0) fit.midMatched++;
                if (g[pick].core) fit.coreMatched++;
                double e = bestDist / gap;
                sumErr += e;
                fit.score += (1.0 - bestDist / tol) * 0.5 + quality(g[pick]) * 0.5;
            }
        }
        if (fit.matched < 3 || fit.midMatched < 2) return null;
        fit.residual = sumErr / fit.matched;
        // 上下行要大致对称且在合理范围；不然像是把别的东西当成了一行。
        if (tTop < gap * 0.45 || tTop > gap * 2.6 || tBot < gap * 0.45 || tBot > gap * 2.6) return null;
        // 九个点框内另有同样大小、却没被用上的圆，说明摆法可能不对，扣分。
        double minP = -0.5, maxP = 4.5, minQ = -tTop - gap * 0.5, maxQ = tBot + gap * 0.5;
        for (int c = 0; c < g.length; c++) {
            if (used[c]) continue;
            double ratio = g[c].diam / d;
            if (ratio < 0.7 || ratio > 1.42) continue;
            double rx = g[c].x - ox;
            double ry = g[c].y - oy;
            double p = (rx * ux + ry * uy) / (gap * gap);
            double q = rx * nx + ry * ny;
            if (p > minP && p < maxP && q > minQ && q < maxQ) fit.score -= 0.5;
        }
        return fit;
    }

    /** 在给定列附近、指定方向上找这一行离中排的距离；找不到返回 NaN。 */
    private static double rowOffset(Candidate[] g, double ox, double oy, double ux, double uy,
                                    double nx, double ny, double gap, double d, int[] cols, int dir) {
        ArrayList<double[]> hits = new ArrayList<>();
        for (Candidate c : g) {
            if (!sizeOk(c, d)) continue;
            double rx = c.x - ox;
            double ry = c.y - oy;
            double p = (rx * ux + ry * uy) / (gap * gap);
            double q = (rx * nx + ry * ny) * dir;
            if (q < gap * 0.45 || q > gap * 2.6) continue;
            for (int col : cols) {
                if (Math.abs(p - col) < 0.3) hits.add(new double[] {col, q});
            }
        }
        if (hits.isEmpty()) return Double.NaN;
        double bestQ = Double.NaN;
        int bestCount = 0;
        double bestSpread = Double.MAX_VALUE;
        for (double[] h : hits) {
            boolean[] cols2 = new boolean[5];
            int count = 0;
            double sum = 0;
            for (double[] o : hits) {
                if (Math.abs(o[1] - h[1]) < gap * 0.25 && !cols2[(int) o[0]]) {
                    cols2[(int) o[0]] = true;
                    count++;
                    sum += o[1];
                }
            }
            double mean = sum / count;
            double spread = Math.abs(mean - h[1]);
            if (count > bestCount || (count == bestCount && spread < bestSpread)) {
                bestCount = count;
                bestQ = mean;
                bestSpread = spread;
            }
        }
        return bestQ;
    }

    private static boolean sizeOk(Candidate c, double d) {
        double ratio = c.diam / d;
        return ratio <= 1.42 && ratio >= (c.core ? 0.4 : 0.7);
    }

    private static double quality(Candidate c) {
        return 0.6 * c.round + 0.4 * Math.min(1.0, c.contrast / 80.0);
    }

    private static String pct(double v) {
        return Math.round(v * 100) + "%";
    }

    private static String summary(ArrayList<Candidate> all) {
        int edge = 0, excl = 0, size = 0, shape = 0, dim = 0, many = 0;
        for (Candidate c : all) {
            if (c.why == null) continue;
            if (c.why.startsWith("贴边")) edge++;
            else if (c.why.startsWith("在排除区")) excl++;
            else if (c.why.startsWith("大小")) size++;
            else if (c.why.startsWith("不够圆")) shape++;
            else if (c.why.startsWith("和背景")) dim++;
            else many++;
        }
        return "扔掉：贴边 " + edge + "、排除区 " + excl + "、大小 " + size + "、不够圆 " + shape
            + "、对比弱 " + dim + "、排名靠后 " + many;
    }

    static boolean isCream(int c) {
        int r = (c >> 16) & 255;
        int g = (c >> 8) & 255;
        int b = c & 255;
        int max = Math.max(r, Math.max(g, b));
        int min = Math.min(r, Math.min(g, b));
        if (r < 205 || g < 185 || b < 155) return false;
        if (max < 210) return false;
        if (max - min > 70) return false;
        return r + 8 >= g;
    }

    private static int luma(int c) {
        return (((c >> 16) & 255) * 299 + ((c >> 8) & 255) * 587 + (c & 255) * 114) / 1000;
    }

    private static byte[] dilate(byte[] mask, int w, int h, int rad) {
        byte[] out = new byte[mask.length];
        int r2 = rad * rad;
        for (int y = 0; y < h; y++) {
            int row = y * w;
            for (int x = 0; x < w; x++) {
                if (mask[row + x] == 0) continue;
                int y0 = Math.max(0, y - rad);
                int y1 = Math.min(h - 1, y + rad);
                int x0 = Math.max(0, x - rad);
                int x1 = Math.min(w - 1, x + rad);
                for (int yy = y0; yy <= y1; yy++) {
                    int dy = yy - y;
                    int dy2 = dy * dy;
                    int dest = yy * w;
                    for (int xx = x0; xx <= x1; xx++) {
                        int dx = xx - x;
                        if (dx * dx + dy2 <= r2) out[dest + xx] = 1;
                    }
                }
            }
        }
        return out;
    }

    private static ArrayList<Candidate> components(int[] argb, byte[] mask, byte[] dil, int w, int h, Options opt) {
        ArrayList<Candidate> out = new ArrayList<>();
        int[] queue = new int[w * h];
        boolean[] seen = new boolean[w * h];
        int shortSide = Math.min(w, h);
        double minD = shortSide * 0.035;
        double maxD = shortSide * 0.16;
        int margin = Math.max(2, (int) Math.round(shortSide * opt.edgeMargin));
        int[] dirs = {-w - 1, -w, -w + 1, -1, 1, w - 1, w, w + 1};
        for (int start = 0; start < dil.length; start++) {
            if (dil[start] == 0 || seen[start]) continue;
            int head = 0;
            int tail = 0;
            queue[tail++] = start;
            seen[start] = true;
            int minX = w, minY = h, maxX = 0, maxY = 0;
            long sumX = 0, sumY = 0;
            int count = 0;
            while (head < tail) {
                int cur = queue[head++];
                int cy = cur / w;
                int cx = cur - cy * w;
                if (mask[cur] != 0) {
                    count++;
                    sumX += cx;
                    sumY += cy;
                    if (cx < minX) minX = cx;
                    if (cy < minY) minY = cy;
                    if (cx > maxX) maxX = cx;
                    if (cy > maxY) maxY = cy;
                }
                for (int dir : dirs) {
                    int nxt = cur + dir;
                    if (nxt < 0 || nxt >= dil.length || seen[nxt] || dil[nxt] == 0) continue;
                    int ny = nxt / w;
                    int nx = nxt - ny * w;
                    if (Math.abs(nx - cx) > 1 || Math.abs(ny - cy) > 1) continue;
                    seen[nxt] = true;
                    queue[tail++] = nxt;
                }
            }
            if (count < 12) continue;
            int bw = maxX - minX + 1;
            int bh = maxY - minY + 1;
            double diam = (bw + bh) / 2.0;
            double aspect = bw / (double) bh;
            double fill = count / (double) (bw * bh);
            int x = (int) Math.round(sumX / (double) count);
            int y = (int) Math.round(sumY / (double) count);
            // 圆的理想填充率是 π/4≈0.785；数字镂空会低一些。
            double round = Math.max(0, 1.0 - Math.abs(Math.log(aspect)) * 2.5)
                * Math.max(0, Math.min(1.0, (fill - 0.30) / (0.785 - 0.30)));
            double contrast = ringContrast(argb, mask, w, h, x, y, diam / 2.0);
            String why = null;
            if (diam < minD || diam > maxD) why = "大小不像键";
            else if (aspect < 0.7 || aspect > 1.43 || fill < 0.33) why = "不够圆";
            else if (minX < margin || minY < margin || maxX >= w - margin || maxY >= h - margin) why = "贴边";
            else if (excluded(opt, x, y)) why = "在排除区";
            else if (contrast < 25) why = "和背景分不开";
            out.add(new Candidate(x, y, diam, round, contrast, why));
        }
        return out;
    }

    /**
     * 距离变换找内切圆。只在「至少一半外圈不是浅色」的地方才算圆形核心，
     * 所以大块浅色区域（提示卡片中间、整屏浅色）不会冒出候选；贴着卡片的键外圈仍有一半以上是暗的。
     */
    static ArrayList<Candidate> diskCores(int[] argb, byte[] mask, int w, int h, Options opt) {
        byte[] closed = erode(dilate(mask, w, h, DILATE), w, h, DILATE);
        int[] dt = chamfer(closed, w, h);
        int shortSide = Math.min(w, h);
        double minR = shortSide * 0.035 / 2.0;
        double maxR = shortSide * 0.16 / 2.0;
        int margin = Math.max(2, (int) Math.round(shortSide * opt.edgeMargin));
        ArrayList<int[]> peaks = new ArrayList<>();
        for (int y = 1; y < h - 1; y++) {
            for (int x = 1; x < w - 1; x++) {
                int v = dt[y * w + x];
                double r = v / 3.0;
                if (r < minR || r > maxR) continue;
                boolean peak = true;
                for (int dy = -1; dy <= 1 && peak; dy++) {
                    for (int dx = -1; dx <= 1; dx++) {
                        if (dt[(y + dy) * w + x + dx] > v) { peak = false; break; }
                    }
                }
                if (peak) peaks.add(new int[] {x, y, v});
            }
        }
        peaks.sort((p, q) -> Integer.compare(q[2], p[2]));
        ArrayList<Candidate> out = new ArrayList<>();
        for (int[] pk : peaks) {
            double r = pk[2] / 3.0 + 0.5;
            boolean near = false;
            for (Candidate c : out) {
                if (Math.hypot(c.x - pk[0], c.y - pk[1]) < Math.max(r, c.diam / 2.0) * 1.2) { near = true; break; }
            }
            if (near) continue;
            // 外圈（1.25r）上不是浅色的比例。
            int outside = 0, total = 0;
            for (int k = 0; k < 32; k++) {
                double a = Math.PI * 2 * k / 32;
                int xx = (int) Math.round(pk[0] + Math.cos(a) * r * 1.25);
                int yy = (int) Math.round(pk[1] + Math.sin(a) * r * 1.25);
                if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
                total++;
                if (closed[yy * w + xx] == 0) outside++;
            }
            double free = total == 0 ? 0 : outside / (double) total;
            if (free < 0.45) continue;
            double diam = 2 * r;
            String why = null;
            if (pk[0] - r < margin || pk[1] - r < margin || pk[0] + r >= w - margin || pk[1] + r >= h - margin) why = "贴边";
            else if (excluded(opt, pk[0], pk[1])) why = "在排除区";
            // 对比度：外圈只取非浅色像素，免得卡片把它拉低。
            double contrast = freeRingContrast(argb, closed, w, h, pk[0], pk[1], r);
            if (why == null && contrast < 25) why = "和背景分不开";
            out.add(new Candidate(pk[0], pk[1], diam, Math.min(1.0, free) * 0.9, contrast, why, true));
            if (out.size() > 200) break;
        }
        return out;
    }

    private static double freeRingContrast(int[] argb, byte[] mask, int w, int h, int cx, int cy, double r) {
        long inSum = 0, outSum = 0;
        int inN = 0, outN = 0;
        int R = (int) Math.ceil(r * 1.6);
        for (int y = Math.max(0, cy - R); y <= Math.min(h - 1, cy + R); y++) {
            for (int x = Math.max(0, cx - R); x <= Math.min(w - 1, cx + R); x++) {
                double dd = Math.hypot(x - cx, y - cy);
                int i = y * w + x;
                if (dd <= r * 0.8) {
                    if (mask[i] != 0) { inSum += luma(argb[i]); inN++; }
                } else if (dd >= r * 1.25 && dd <= r * 1.6 && mask[i] == 0) {
                    outSum += luma(argb[i]);
                    outN++;
                }
            }
        }
        if (inN == 0 || outN == 0) return 0;
        return inSum / (double) inN - outSum / (double) outN;
    }

    private static byte[] erode(byte[] mask, int w, int h, int rad) {
        byte[] inv = new byte[mask.length];
        for (int i = 0; i < mask.length; i++) inv[i] = (byte) (mask[i] == 0 ? 1 : 0);
        byte[] d = dilate(inv, w, h, rad);
        byte[] out = new byte[mask.length];
        for (int i = 0; i < mask.length; i++) out[i] = (byte) (d[i] == 0 ? 1 : 0);
        return out;
    }

    /** 3-4 倒角距离变换，值约等于 3×像素距离。 */
    private static int[] chamfer(byte[] m, int w, int h) {
        int big = 1 << 28;
        int[] d = new int[w * h];
        for (int i = 0; i < d.length; i++) d[i] = m[i] == 0 ? 0 : big;
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                int i = y * w + x;
                if (d[i] == 0) continue;
                int v = d[i];
                if (x == 0 || y == 0 || x == w - 1 || y == h - 1) v = Math.min(v, 3);
                if (x > 0) v = Math.min(v, d[i - 1] + 3);
                if (y > 0) {
                    v = Math.min(v, d[i - w] + 3);
                    if (x > 0) v = Math.min(v, d[i - w - 1] + 4);
                    if (x < w - 1) v = Math.min(v, d[i - w + 1] + 4);
                }
                d[i] = v;
            }
        }
        for (int y = h - 1; y >= 0; y--) {
            for (int x = w - 1; x >= 0; x--) {
                int i = y * w + x;
                if (d[i] == 0) continue;
                int v = d[i];
                if (x < w - 1) v = Math.min(v, d[i + 1] + 3);
                if (y < h - 1) {
                    v = Math.min(v, d[i + w] + 3);
                    if (x < w - 1) v = Math.min(v, d[i + w + 1] + 4);
                    if (x > 0) v = Math.min(v, d[i + w - 1] + 4);
                }
                d[i] = v;
            }
        }
        return d;
    }

    private static boolean excluded(Options opt, int x, int y) {
        for (Rect r : opt.exclude) if (r.contains(x, y)) return true;
        return false;
    }

    /** 圆内亮度减去外圈环带亮度。浅色背景上的浅色斑块对比会很低。 */
    private static double ringContrast(int[] argb, byte[] mask, int w, int h, int cx, int cy, double r) {
        long inSum = 0, outSum = 0;
        int inN = 0, outN = 0;
        double r1 = r * 1.25, r2 = r * 1.6;
        int R = (int) Math.ceil(r2);
        int step = Math.max(1, R / 12);
        for (int y = Math.max(0, cy - R); y <= Math.min(h - 1, cy + R); y += step) {
            for (int x = Math.max(0, cx - R); x <= Math.min(w - 1, cx + R); x += step) {
                double dd = Math.hypot(x - cx, y - cy);
                int i = y * w + x;
                if (dd <= r * 0.8) {
                    if (mask[i] != 0) { inSum += luma(argb[i]); inN++; }
                } else if (dd >= r1 && dd <= r2) {
                    outSum += luma(argb[i]);
                    outN++;
                }
            }
        }
        if (inN == 0 || outN == 0) return 0;
        return inSum / (double) inN - outSum / (double) outN;
    }
}
