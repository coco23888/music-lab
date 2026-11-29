package vip.rocom.handpan;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;

/**
 * 全屏透明层：画出九个点（带键名），接住所有触摸，绝不漏给下面的游戏。
 * 坐标一律用 getRawX/getRawY（屏幕像素），和截图、手势是同一套坐标。
 */
final class CalibrationView extends View {
    interface Listener {
        /** 状态变了（点数、选中、提示），让外面刷新按钮和提示文字。 */
        void onChanged(String hint);
    }

    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint dashed = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint dim = new Paint();
    private final Paint small = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;
    private Calibration calib;
    private Listener listener;
    private boolean moving;
    private final int[] origin = new int[2];

    CalibrationView(Context context) {
        super(context);
        density = context.getResources().getDisplayMetrics().density;
        fill.setStyle(Paint.Style.FILL);
        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(2.5f * density);
        dashed.setStyle(Paint.Style.STROKE);
        dashed.setStrokeWidth(2.5f * density);
        dashed.setPathEffect(new DashPathEffect(new float[] {6 * density, 5 * density}, 0));
        text.setColor(0xFFFFFFFF);
        text.setTextSize(15 * density);
        text.setTextAlign(Paint.Align.CENTER);
        text.setFakeBoldText(true);
        text.setShadowLayer(3 * density, 0, 0, 0xFF000000);
        dim.setColor(0x40000000);
        small.setTextSize(12 * density);
        small.setTextAlign(Paint.Align.CENTER);
        small.setShadowLayer(3 * density, 0, 0, 0xFF000000);
    }

    void bind(Calibration calibration, Listener l) {
        calib = calibration;
        listener = l;
        moving = false;
        invalidate();
    }

    float grabRadius() {
        return 28 * density;
    }

    @Override
    protected void onDraw(Canvas canvas) {
        canvas.drawRect(0, 0, getWidth(), getHeight(), dim);
        if (calib == null) return;
        getLocationOnScreen(origin);
        float r = 20 * density;
        int next = calib.next();
        for (int i = 0; i < Calibration.COUNT; i++) {
            if (!calib.has(i)) continue;
            float x = calib.x(i) - origin[0];
            float y = calib.y(i) - origin[1];
            PadFinder.Source src = calib.source(i);
            int color = colorOf(src);
            if (i == calib.selected()) color = 0xFFFF7B72;
            fill.setColor((color & 0x00FFFFFF) | 0x55000000);
            canvas.drawCircle(x, y, r, fill);
            boolean weak = src == PadFinder.Source.INFERRED || src == PadFinder.Source.APPROX;
            Paint stroke = weak ? dashed : ring;
            stroke.setColor(color);
            canvas.drawCircle(x, y, r, stroke);
            canvas.drawLine(x - 6 * density, y, x + 6 * density, y, stroke);
            canvas.drawLine(x, y - 6 * density, x, y + 6 * density, stroke);
            if (weak) {
                small.setColor(color);
                canvas.drawText(src == PadFinder.Source.APPROX ? "近似，需调整" : "推断，需确认", x, y + r + 16 * density, small);
            }
            canvas.drawText(PadFinder.NAMES[i], x, y - r - 6 * density, text);
        }
        if (next >= 0) {
            canvas.drawText("下一个：" + PadFinder.NAMES[next], getWidth() / 2f, getHeight() - 24 * density, text);
        }
    }

    /** 绿=高置信看见，橙=近似（粘连），黄=布局推断，蓝=手动。和离线预览图同一套。 */
    static int colorOf(PadFinder.Source src) {
        if (src == PadFinder.Source.DETECTED) return 0xFF3FB950;
        if (src == PadFinder.Source.APPROX) return 0xFFF0883E;
        if (src == PadFinder.Source.INFERRED) return 0xFFF0D429;
        return 0xFF58A6FF;
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        if (calib == null) return true;
        float x = event.getRawX();
        float y = event.getRawY();
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN: {
                String why = calib.tap(x, y, grabRadius());
                if (calib.selected() >= 0) {
                    calib.beginMove();
                    moving = true;
                }
                changed(why);
                break;
            }
            case MotionEvent.ACTION_MOVE:
                if (moving) {
                    String why = calib.moveSelected(x, y);
                    invalidate();
                    if (why != null) changed(why);
                }
                break;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                if (moving) {
                    calib.endMove();
                    moving = false;
                    changed(null);
                }
                break;
            default:
                break;
        }
        // 永远吃掉：校准时的手指不能传到游戏里。
        return true;
    }

    private void changed(String why) {
        invalidate();
        if (listener != null) listener.onChanged(why);
    }
}
