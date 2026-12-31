package com.medika.phone;

import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.List;
import java.util.ArrayList;

/** Local, exact name/code explanations. Search is intentionally separate from result matching. */
final class Lookup {
    private final MEDIKAActivity activity;
    private final Paper ui;
    private final Library library;
    private String query = "";
    private int limit = 24;

    Lookup(MEDIKAActivity activity, Paper ui, Library library) {
        this.activity = activity;
        this.ui = ui;
        this.library = library;
    }

    void open() { activity.show(this::browse); }

    private void browse() {
        ui.start("MEDIKA", activity::back);
        ui.intro("Look up a test", "Search by name, abbreviation or LOINC code.");
        EditText field = new EditText(activity);
        field.setHint(Strings.of("Try ferritin, A1c or 718-7"));
        field.setContentDescription(Strings.of("Search the test library"));
        field.setSingleLine(true);
        field.setTextColor(ui.ink);
        field.setHintTextColor(ui.quiet);
        field.setTextSize(16);
        field.setText(query);
        field.setSelection(query.length());
        field.setSaveEnabled(false);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        field.setImeOptions(EditorInfo.IME_ACTION_DONE | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        field.setBackground(ui.shape(ui.surface, 16, ui.teal));
        field.setMinimumHeight(ui.dp(54));
        ui.pad(field, 16, 12);
        ui.add(ui.body, field, 19);
        LinearLayout list = ui.col();
        ui.add(ui.body, list, 16);
        field.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) {
                query = s.toString();
                limit = 24;
                populate(list);
            }
        });
        populate(list);
    }

    private void populate(LinearLayout list) {
        list.removeAllViews();
        List<Library.Test> matches = new ArrayList<>();
        for (Library.Test t : library.tests) if (query.isEmpty() || t.matches(query)) matches.add(t);
        TextView count = ui.label(matches.size() == 1 ? "1 TEST" : matches.size() + " TESTS", ui.teal);
        count.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(list, count, 0);
        if (matches.isEmpty()) {
            ui.note(list, "Try the shorter name on the report, or check the spelling. Only tests in this offline library appear.");
            return;
        }
        LinearLayout panel = ui.group(ui.surface, 0);
        ui.add(list, panel, 9);
        for (int i = 0; i < Math.min(limit, matches.size()); i++) {
            Library.Test t = matches.get(i);
            if (i != 0) ui.rule(panel);
            LinearLayout row = ui.row();
            ui.pad(row, 16, 14);
            LinearLayout info = ui.col();
            ui.add(info, ui.text(t.title, 17, ui.ink, true), 0);
            ui.add(info, ui.text(t.what, 14, ui.quiet, false), 5);
            ui.expand(row, info);
            ui.inline(row, ui.text("›", 23, ui.teal, false), 13);
            row.setContentDescription(t.title + ". " + t.what);
            ui.action(row, () -> activity.show(() -> details(t)), 0, 15, 0);
            ui.add(panel, row, 0);
        }
        if (matches.size() > limit) ui.add(list, ui.link("Show more tests", () -> {
            limit += 24;
            populate(list);
        }), 10);
    }

    private void details(Library.Test test) {
        ui.start("Library", activity::back);
        ui.intro(test.title, test.what);
        if (test.codes.length > 0) ui.note(ui.body, "LOINC  " + String.join("  ·  ", test.codes));
        explain(ui, test);
    }

    static void explain(Paper ui, Library.Test test) {
        Library.Guide guide = test.guide;
        if (guide != null) {
            LinearLayout story = ui.group(ui.surface, 18);
            ui.add(story, ui.label("READING GUIDE", ui.teal), 0);
            ui.add(story, ui.heading(guide.title, 23), 10);
            ui.add(story, ui.text(guide.insight, 16, ui.ink, false), 10);
            ui.add(story, ui.text(guide.detail, 15, ui.quiet, false), 11);
            ui.add(ui.body, story, 17);
        }
        LinearLayout visit = ui.group(ui.tint, 18);
        ui.add(visit, ui.label("ASK AT YOUR VISIT", ui.teal), 0);
        ui.add(visit, ui.heading(guide == null ? "How does this test fit with my symptoms and other results?" : guide.question, 21), 9);
        ui.add(ui.body, visit, 12);
        if (guide != null) {
            ui.note(ui.body, "Reference checked " + guide.checked + "\n" + guide.url);
        }
        ui.note(ui.body, "Use the range printed on your own report. Talk to your clinician before making a medical decision.");
    }
}
