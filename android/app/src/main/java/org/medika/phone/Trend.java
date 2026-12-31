package com.medika.phone;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.MotionEvent;
import android.view.View;

import java.math.BigDecimal;
import java.math.MathContext;
import java.util.List;
import java.util.function.IntConsumer;

/** Time on the horizontal axis, one unit per series. Same-day duplicates never reach this chart. */
final class Trend extends View {
    private final Paper ui;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final List<Reading> values;
    private final float[] fraction, height;
    private final int stroke, warning, background, grid;
    private final IntConsumer picked;
    private int selected;

    Trend(Paper ui, Reading.Series series, boolean hero, IntConsumer picked) {
        super(ui.activity);
        this.ui = ui;
        this.picked = picked;
        stroke = hero ? Paper.MINT : ui.teal;
        warning = hero ? Paper.APRICOT : ui.clay;
        background = hero ? Paper.HERO : ui.surface;
        grid = hero ? 0x407fe3c9 : ui.line;
        values = series.plot;
        int n = values.size();
        if (n < 2) throw new IllegalArgumentException();
        long day = values.get(n - 1).date.toEpochDay();
        long span = values.get(0).date.toEpochDay() - day;
        BigDecimal low = values.get(0).number, high = low;
        for (Reading row : values) {
            low = row.number.min(low);
            high = row.number.max(high);
        }
        fraction = new float[n];
        height = new float[n];
        for (int i = 0; i < n; i++) {
            Reading r = values.get(i);
            fraction[i] = (float) (r.date.toEpochDay() - day) / span;
            height[i] = high.compareTo(low) == 0 ? .5f :
                    r.number.subtract(low).divide(high.subtract(low), MathContext.DECIMAL64).floatValue();
        }
        setMinimumHeight(ui.dp(hero ? (ui.compact ? 78 : 98) : 128));
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        // All dates and numbers can also be selected with labelled, keyboard-accessible controls.
        if (picked != null) setClickable(true);
    }

    void select(int index) {
        selected = index;
        invalidate();
    }

    private float x(int i) { return ui.dp(11) + fraction[i] * (getWidth() - ui.dp(22)); }
    private float y(int i) { return getHeight() - ui.dp(15) - height[i] * (getHeight() - ui.dp(30)); }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        paint.setStyle(Paint.Style.STROKE);
        paint.setColor(grid);
        paint.setStrokeWidth(Math.max(1, ui.dp(.65f)));
        for (int n = 0; n < 3; n++) {
            float y = ui.dp(15) + n * (getHeight() - ui.dp(30)) / 2f;
            canvas.drawLine(0, y, getWidth(), y, paint);
        }
        if (picked != null) canvas.drawLine(x(selected), 0, x(selected), getHeight(), paint);
        path.reset();
        path.moveTo(x(0), y(0));
        for (int i = 1; i < values.size(); i++) path.lineTo(x(i), y(i));
        paint.setStrokeWidth(ui.dp(2.2f));
        paint.setStrokeJoin(Paint.Join.ROUND);
        paint.setColor(stroke);
        canvas.drawPath(path, paint);
        for (int i = values.size() - 1; i >= 0; i--) if (i != selected) point(canvas, i);
        point(canvas, selected);
    }

    private void point(Canvas canvas, int i) {
        final boolean flag = values.get(i).flagged();
        int color = flag ? warning : stroke;
        float px = x(i), py = y(i), r = ui.dp(values.size() > 24 && i != selected ? 2 : 4.1f);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(background);
        canvas.drawCircle(px, py, r + ui.dp(1.6f), paint);
        paint.setColor(color);
        if (flag) {
            r *= 1.32f;
            path.reset();
            path.moveTo(px, py - r);
            path.lineTo(px + r, py);
            path.lineTo(px, py + r);
            path.lineTo(px - r, py);
            path.close();
            canvas.drawPath(path, paint);
        } else canvas.drawCircle(px, py, r, paint);
        if (i == selected) {
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(ui.dp(1.5f));
            canvas.drawCircle(px, py, ui.dp(8), paint);
        }
    }

    @Override public boolean onTouchEvent(MotionEvent event) {
        if (picked == null) return false;
        if (event.getActionMasked() == MotionEvent.ACTION_UP) {
            int target = 0;
            for (int i = 1; i < values.size(); i++) {
                if (Math.abs(x(i) - event.getX()) < Math.abs(x(target) - event.getX())) target = i;
            }
            picked.accept(target);
            performClick();
        }
        return true;
    }

    @Override public boolean performClick() {
        super.performClick();
        return true;
    }
}
