package org.haven.phone;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Build;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Shared layout, type and accessible controls for the local reader. */
final class Paper {
    static final int FULL = ViewGroup.LayoutParams.MATCH_PARENT;
    static final int WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    static final int WHITE = 0xffffffff;
    static final int HERO = 0xff094642;
    static final int MINT = 0xff9ce6d3;
    static final int APRICOT = 0xffffb983;

    final Activity activity;
    final boolean night, compact, stacking;
    final int base, surface, ink, quiet, teal, tint, line, clay, peach, onTeal, red, blush;
    final int x;
    final Typeface face;
    final View shell;
    private final LinearLayout page;
    LinearLayout body, nav, dock;
    ScrollView scroll;

    @SuppressWarnings("deprecation")
    Paper(Activity activity, Typeface typeface) {
        this.activity = activity;
        this.face = typeface;
        Configuration config = activity.getResources().getConfiguration();
        night = (config.uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        compact = config.screenWidthDp < 375 || config.screenHeightDp < 660;
        stacking = config.fontScale > 1.2f || config.screenWidthDp < 333;
        base = night ? 0xff101e1d : 0xfff7f9f6;
        surface = night ? 0xff192b29 : WHITE;
        ink = night ? 0xffecf5f1 : 0xff142f31;
        quiet = night ? 0xffb3c9c5 : 0xff506765;
        teal = night ? 0xff80dfca : 0xff006a62;
        tint = night ? 0xff1e433f : 0xffdff2eb;
        line = night ? 0xff34504c : 0xffdce6e1;
        clay = night ? 0xfffdc094 : 0xff924718;
        peach = night ? 0xff513c2c : 0xfffae9d6;
        onTeal = night ? 0xff0e302e : WHITE;
        red = night ? 0xffffc0b0 : 0xff882d20;
        blush = night ? 0xff502a29 : 0xffffe3dc;
        x = compact ? 17 : 22;
        activity.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout frame = col();
        frame.setBackgroundColor(base);
        frame.setGravity(Gravity.CENTER_HORIZONTAL);
        frame.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        if (Build.VERSION.SDK_INT >= 29) {
            frame.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
            activity.getWindow().setNavigationBarContrastEnforced(false);
        }
        if (Build.VERSION.SDK_INT >= 30) {
            activity.getWindow().setDecorFitsSystemWindows(false);
            frame.setOnApplyWindowInsetsListener((v, insets) -> {
                android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            });
            activity.getWindow().setNavigationBarColor(0);
            activity.getWindow().setStatusBarColor(0);
        }
        page = col();
        frame.addView(page, new LinearLayout.LayoutParams(config.screenWidthDp > 620 ? dp(620) : FULL, FULL));
        shell = frame;
        activity.setContentView(shell);
        if (Build.VERSION.SDK_INT >= 30) {
            if (activity.getWindow().getInsetsController() != null) {
                int lights = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                activity.getWindow().getInsetsController().setSystemBarsAppearance(night ? 0 : lights, lights);
            }
        }
    }

    static Typeface editor(Activity activity) {
        try {
            return new Typeface.Builder(activity.getAssets(), "Fraunces.ttf")
                    .setFontVariationSettings("'wght' 530, 'opsz' 40, 'SOFT' 50").build();
        } catch (RuntimeException ignored) {
            return Typeface.SERIF;
        }
    }

    int dp(float value) {
        return Math.round(value * activity.getResources().getDisplayMetrics().density);
    }

    void start(String title, Runnable back) {
        page.removeAllViews();
        nav = row();
        pad(nav, x, compact ? 4 : 8);
        if (back == null) {
            android.text.SpannableString word = new android.text.SpannableString("MEDIKA.");
            word.setSpan(new android.text.style.ForegroundColorSpan(0xffdc8652), 6, 7, 0);
            TextView mark = heading("MEDIKA.", 30);
            mark.setText(word);
            mark.setTextColor(teal);
            expand(nav, mark);
        } else {
            TextView previous = link("‹  " + title, back);
            previous.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
            previous.setContentDescription(Strings.of("Back to " + title));
            previous.setPadding(0, 0, dp(6), 0);
            expand(nav, previous);
        }
        add(page, nav, 0);
        scroll = new ScrollView(activity);
        scroll.setSaveEnabled(false);
        scroll.setOverScrollMode(View.OVER_SCROLL_IF_CONTENT_SCROLLS);
        scroll.setVerticalScrollBarEnabled(false);
        body = col();
        body.setPadding(dp(x), dp(compact ? 6 : 12), dp(x), dp(26));
        scroll.addView(body, FULL, WRAP);
        page.addView(scroll, new LinearLayout.LayoutParams(FULL, 0, 1f));
        dock = col();
        add(page, dock, 0);
        if (Build.VERSION.SDK_INT >= 28) body.setAccessibilityPaneTitle(title);
    }

    void bottom(View button) {
        // Keep the action in the scroll view if the keyboard or larger
        // type could leave too little room to read a selection.
        if (stacking || activity.getResources().getConfiguration().screenHeightDp < 500) {
            add(body, button, 18);
        } else {
            pad(dock, x, compact ? 9 : 14);
            add(dock, button, 0);
        }
    }

    LinearLayout col() {
        LinearLayout layout = new LinearLayout(activity);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setSaveEnabled(false);
        return layout;
    }

    LinearLayout row() {
        LinearLayout layout = col();
        layout.setOrientation(LinearLayout.HORIZONTAL);
        layout.setGravity(Gravity.CENTER_VERTICAL);
        layout.setBaselineAligned(false);
        return layout;
    }

    LinearLayout group(int color, int padding) {
        LinearLayout panel = col();
        panel.setBackground(shape(color, 21, color == surface ? line : 0));
        pad(panel, padding, padding);
        return panel;
    }

    void pad(View view, int horizontal, int vertical) {
        view.setPadding(dp(horizontal), dp(vertical), dp(horizontal), dp(vertical));
    }

    void add(LinearLayout parent, View view, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(FULL, WRAP);
        params.topMargin = dp(gap);
        parent.addView(view, params);
    }

    void expand(LinearLayout parent, View view) {
        parent.addView(view, new LinearLayout.LayoutParams(0, WRAP, 1f));
    }

    void inline(LinearLayout parent, View view, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(WRAP, WRAP);
        params.setMarginStart(dp(gap));
        parent.addView(view, params);
    }

    void rule(LinearLayout parent) {
        View rule = new View(activity);
        rule.setBackgroundColor(line);
        parent.addView(rule, FULL, Math.max(1, dp(0.65f)));
    }

    GradientDrawable shape(int color, int radius, int edge) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(radius));
        if (edge != 0) drawable.setStroke(Math.max(1, dp(1)), edge);
        return drawable;
    }

    TextView text(String value, int sp, int color, boolean medium) {
        TextView t = new TextView(activity);
        t.setSaveEnabled(false);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setText(Strings.of(value));
        t.setTypeface(Typeface.create(medium ? "sans-serif-medium" : "sans-serif", Typeface.NORMAL));
        t.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        t.setIncludeFontPadding(false);
        t.setLineSpacing(dp(2), 1.07f);
        return t;
    }

    TextView heading(String value, int sp) {
        TextView t = text(value, sp, ink, false);
        t.setTypeface(face == null ? Typeface.SERIF : face);
        t.setLetterSpacing(-0.032f);
        t.setLineSpacing(0, 1.01f);
        if (Build.VERSION.SDK_INT >= 28) t.setAccessibilityHeading(true);
        return t;
    }

    TextView label(String value, int color) {
        TextView t = text(value, 12, color, true);
        t.setLetterSpacing(0.079f);
        return t;
    }

    void intro(String title, String detail) {
        add(body, heading(title, compact ? 31 : 36), 0);
        if (!detail.isEmpty()) add(body, text(detail, 16, quiet, false), 8);
    }

    void note(LinearLayout parent, String value) {
        add(parent, text(value, 14, quiet, false), 10);
    }

    TextView link(String text, Runnable action) {
        TextView t = text(text, 15, teal, true);
        t.setGravity(Gravity.CENTER);
        pad(t, 8, 7);
        action(t, action, 0, 14, 0);
        return t;
    }

    TextView primary(String text, Runnable onTap) {
        TextView t = text(text, 17, onTeal, true);
        t.setGravity(Gravity.CENTER);
        pad(t, 14, 16);
        action(t, onTap, teal, 17, 0);
        return t;
    }

    void action(View v, Runnable callback, int color, int radius, int edge) {
        v.setMinimumHeight(dp(48));
        v.setBackground(new RippleDrawable(ColorStateList.valueOf(night ? 0x32ffffff : 0x25006a62),
                shape(color, radius, edge), shape(WHITE, radius, 0)));
        v.setFilterTouchesWhenObscured(true);
        v.setOnClickListener(ignored -> callback.run());
        v.setFocusable(true);
        v.setAccessibilityDelegate(new View.AccessibilityDelegate() {
            @Override public void onInitializeAccessibilityNodeInfo(View host, AccessibilityNodeInfo info) {
                super.onInitializeAccessibilityNodeInfo(host, info);
                info.setClassName(Button.class.getName());
            }
        });
    }
}
