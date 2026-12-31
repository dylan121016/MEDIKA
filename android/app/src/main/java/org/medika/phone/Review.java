package com.medika.phone;

import android.content.res.ColorStateList;
import android.view.Gravity;
import android.view.View;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.function.IntConsumer;

/** Holds one review. Selections are empty on entry and never shared between sessions. */
final class Review {
    private final MEDIKAActivity activity;
    private final Paper ui;
    private final Library library;
    private final Results report;
    private final Set<Reading> selected = new LinkedHashSet<>();
    private boolean flaggedOnly;
    private int seriesCount = 24, rowCount = 36;
    private TextView review;

    Review(MEDIKAActivity activity, Paper ui, Library library, Results report) {
        this.activity = activity;
        this.ui = ui;
        this.library = library;
        this.report = report;
    }

    void open() { activity.show(this::overview); }

    void openFirst() {
        open();
        openDetails(report.series.get(0));
    }

    private void overview() {
        ui.start("MEDIKA", activity::closeReview);
        ui.inline(ui.nav, ui.link("Close", activity::closeReview), 6);
        ui.intro(report.sample ? "Sample results" : "Your lab results",
                report.sample ? "Fictional results. Explore the tests and how they changed." :
                        report.source + " · Check that every result belongs to the same person.");
        int flags = 0, unconfirmed = 0, critical = 0;
        for (Reading row : report.readings) {
            if (row.flagged()) flags++;
            if (row.critical()) critical++;
            if (!row.status.equals("final") || row.date == null) unconfirmed++;
        }
        if (critical > 0) {
            warning("The report marks " + quantity(critical, "result") + " as critical. Follow the lab’s instructions and contact a clinician now. For a possible emergency, call local emergency services now.", true);
        }
        if (report.skipped > 0 || unconfirmed > 0) {
            String missing = report.skipped == 0 ? "" : quantity(report.skipped, "entry") + " omitted. ";
            String check = unconfirmed == 0 ? "" : "Check dates or status for " + quantity(unconfirmed, "result") + ". ";
            warning(missing + check + "This may be a partial view. Check the latest original report.", false);
        }
        LinearLayout stats = ui.group(ui.tint, 17);
        ui.add(stats, ui.heading(quantity(report.readings.size(), "reading") + " in this view", 22), 0);
        ui.add(stats, ui.text(flags == 0 ? "No supported flags shown. This doesn’t establish that all results are in range."
                : quantity(flags, "flag") + " from the source. Tap a test to see each date.", 15, ui.ink, false), 6);
        ui.add(ui.body, stats, 16);
        if (flags != 0) {
            TextView toggle = ui.link(flaggedOnly ? "Show every test" : "Tests with flags only", () -> {
                flaggedOnly = !flaggedOnly;
                int position = ui.scroll.getScrollY();
                overview();
                ui.scroll.post(() -> ui.scroll.scrollTo(0, position));
            });
            ui.add(ui.body, toggle, 2);
        }
        int count = 0;
        for (Reading.Series series : report.series) {
            if (flaggedOnly && series.flagged == 0) continue;
            if (++count > seriesCount) {
                more(ui.body, () -> { seriesCount += 24; overview(); });
                break;
            }
            Reading r = series.latest;
            LinearLayout card = ui.group(ui.surface, 16);
            LinearLayout names = ui.row();
            ui.expand(names, ui.heading(r.title, 21));
            ui.inline(names, ui.text("›", 26, ui.teal, false), 10);
            ui.add(card, names, 0);
            ui.add(card, ui.text(r.result(), 20, ui.ink, true), 4);
            String info = r.when() + "  ·  " + quantity(series.latestFirst.size(), "reading");
            ui.add(card, ui.text(info, 14, ui.quiet, false), 6);
            if (series.flagged != 0) {
                ui.add(card, ui.text("◆  " + quantity(series.flagged, "flag") + (r.flagged() ? "  ·  " + r.flagLabel() : " on earlier results"),
                        14, ui.clay, true), 6);
            }
            if (!r.status.equals("final")) ui.add(card, ui.text(status(r), 14, ui.clay, true), 6);
            ui.action(card, () -> openDetails(series), ui.surface, 18, ui.line);
            ui.add(ui.body, card, 10);
        }
        ui.note(ui.body, "Some flags, reference ranges and tests may be missing. Confirm decisions with your clinician.");
        if (report.sample) ui.bottom(ui.primary("Close sample", activity::closeReview));
        else ui.bottom(ui.primary("Choose results for Mac", () -> activity.show(this::choose)));
    }

    private static String quantity(int n, String singular) {
        if (n == 1) return "1 " + singular;
        return n + " " + (singular.equals("entry") ? "entries" : singular + "s");
    }

    private static String status(Reading r) {
        return "unknown".equals(r.status) ? "Status unknown · Check the final report"
                : r.status.equals("final") ? "Final" : "Marked " + r.status + " · Check for an earlier version";
    }

    private void warning(String text, boolean critical) {
        TextView notice = ui.text(text, 15, critical ? ui.red : ui.clay, true);
        notice.setBackground(ui.shape(critical ? ui.blush : ui.peach, 15, 0));
        ui.pad(notice, 15, 14);
        ui.add(ui.body, notice, 12);
    }

    private void more(LinearLayout parent, Runnable open) {
        ui.add(parent, ui.link("Show more", () -> {
            int position = ui.scroll.getScrollY();
            open.run();
            ui.scroll.post(() -> ui.scroll.scrollTo(0, position));
        }), 10);
    }

    private void openDetails(Reading.Series series) {
        rowCount = 36;
        activity.show(() -> detail(series));
    }

    private void detail(Reading.Series series) {
        ui.start(report.sample ? "Sample results" : "Results", activity::back);
        if (report.sample) ui.inline(ui.nav, ui.label("SAMPLE", ui.clay), 8);
        if (!report.sample) ui.inline(ui.nav, ui.link("Close", activity::closeReview), 5);
        Reading r = series.latest;
        Library.Test test = library.find(r.title, r.loinc);
        ui.intro(r.title, test == null ? "" : test.what);
        if (!series.plot.isEmpty()) trend(series);
        else if (series.latestFirst.size() > 1) {
            ui.note(ui.body, "No connecting line. A trend needs distinct dates, final numbers, the same test code and the same units.");
        }
        ui.add(ui.body, ui.label("REPORTED RESULTS", ui.quiet), 20);
        LinearLayout history = ui.group(ui.surface, 0);
        ui.add(ui.body, history, 9);
        int count = 0;
        for (Reading row : series.latestFirst) {
            if (++count > rowCount) {
                more(history, () -> { rowCount += 36; detail(series); });
                break;
            }
            if (count > 1) ui.rule(history);
            ui.add(history, item(row, false), 0);
        }
        if (!r.loinc.isEmpty()) ui.note(ui.body, "LOINC  " + r.loinc);
        if (test != null) Lookup.explain(ui, test);
        else ui.note(ui.body, "There isn’t an exact match in the offline library. Ask your clinician what this test measures and how to read it.");
        if (!report.sample) ui.bottom(ui.primary("Choose results for Mac", () -> activity.show(this::choose)));
    }

    private void trend(Reading.Series series) {
        LinearLayout card = ui.group(ui.surface, 16);
        LinearLayout valueBox = ui.col();
        ui.add(card, valueBox, 0);
        LinearLayout controls = ui.row();
        TextView date = ui.text("", 14, ui.ink, true);
        TextView changeLabel = ui.text("", 15, ui.quiet, false);
        date.setGravity(Gravity.CENTER);
        int[] index = {0};
        TextView previous = ui.text("‹", 30, ui.teal, true), next = ui.text("›", 30, ui.teal, true);
        previous.setContentDescription(Strings.of("Earlier result"));
        next.setContentDescription(Strings.of("Later result"));
        previous.setGravity(Gravity.CENTER);
        next.setGravity(Gravity.CENTER);
        Trend[] chart = new Trend[1];
        IntConsumer change = position -> {
            if (position < 0 || position >= series.plot.size()) return;
            index[0] = position;
            Reading selected = series.plot.get(position);
            date.setText(Strings.of(selected.when()));
            changeLabel.setText(Strings.of(series.change(position)));
            valueBox.removeAllViews();
            ui.add(valueBox, ui.text(selected.result(), 24, ui.ink, true), 0);
            String reading = selected.flagLabel().isEmpty() ? "No flag available" : selected.flagLabel();
            if (!selected.range.isEmpty()) reading += "  ·  Report range " + selected.range;
            ui.add(valueBox, ui.text(reading, 14, selected.flagged() ? ui.clay : ui.quiet, true), 5);
            valueBox.setContentDescription(selected.when() + ". " + selected.result() + ". " + reading + ". " + changeLabel.getText());
            valueBox.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
            enabled(previous, position + 1 < series.plot.size());
            enabled(next, position > 0);
            chart[0].select(position);
        };
        chart[0] = new Trend(ui, series, false, change);
        ui.add(card, chart[0], 11);
        ui.action(previous, () -> change.accept(index[0] + 1), ui.tint, 17, 0);
        ui.action(next, () -> change.accept(index[0] - 1), ui.tint, 17, 0);
        controls.addView(previous, ui.dp(48), ui.dp(48));
        ui.expand(controls, date);
        controls.addView(next, ui.dp(48), ui.dp(48));
        ui.add(card, controls, 6);
        change.accept(0);
        if (series.flagged > 0) ui.add(card, ui.text("◆  Flagged by the source", 14, ui.clay, true), 11);
        ui.add(card, changeLabel, 8);
        ui.add(ui.body, card, 17);
        ui.note(ui.body, "Different labs can use different methods. These numbers alone can’t tell you why a result changed.");
    }

    private static void enabled(View control, boolean enabled) {
        control.setEnabled(enabled);
        control.setAlpha(enabled ? 1f : .48f);
    }

    private LinearLayout item(Reading row, boolean transfer) {
        LinearLayout text = ui.col();
        ui.pad(text, 15, 14);
        if (transfer) ui.add(text, ui.text(row.title, 16, ui.ink, true), 0);
        ui.add(text, ui.text(row.when(), 14, ui.quiet, false), transfer ? 4 : 0);
        ui.add(text, ui.text(row.result(), 18, ui.ink, true), 5);
        String range = row.range.isEmpty() ? "Range not available" : "Report range " + row.range;
        ui.add(text, ui.text(range, 14, ui.quiet, false), 4);
        String marker = row.flagLabel().isEmpty() ? "No flag available" : row.flagLabel();
        if (transfer && !row.flag.isEmpty()) marker += " (" + row.flag + ")";
        if (transfer || row.flagged()) ui.add(text, ui.text(marker, 14, row.critical() ? ui.red :
                row.flagged() ? ui.clay : ui.quiet, true), 5);
        if (transfer || !row.status.equals("final")) ui.add(text, ui.text(status(row), 14,
                "final".equals(row.status) ? ui.quiet : ui.clay, false), 4);
        if (transfer && !row.loinc.isEmpty()) ui.add(text, ui.text("LOINC  " + row.loinc, 14, ui.quiet, false), 4);
        return text;
    }

    private void choose() {
        ui.start("Results", activity::back);
        ui.inline(ui.nav, ui.link("Close", activity::closeReview), 5);
        ui.intro("Choose results", "Select up to 100 readings for one person. Only checked results will go into the ZIP.");
        review = ui.primary("", () -> {
            if (!selected.isEmpty()) activity.show(this::preview);
        });
        refresh();
        int count = 0;
        for (Reading row : report.readings) {
            if (++count > rowCount) {
                more(ui.body, () -> { rowCount += 36; choose(); });
                break;
            }
            LinearLayout entry = ui.row();
            LinearLayout text = item(row, true);
            ui.expand(entry, text);
            CheckBox pick = new CheckBox(activity);
            pick.setSaveEnabled(false);
            pick.setButtonTintList(ColorStateList.valueOf(ui.teal));
            pick.setMinimumHeight(ui.dp(48));
            pick.setMinimumWidth(ui.dp(48));
            pick.setFilterTouchesWhenObscured(true);
            pick.setChecked(selected.contains(row));
            pick.setContentDescription(Strings.of("Include " + row.title + ", " + row.result() + ", " + row.when()));
            pick.setOnCheckedChangeListener((box, checked) -> {
                if (checked && selected.size() >= Transfer.MAX) {
                    box.setChecked(false);
                    review.setText(Strings.of("100 selected · Review"));
                    return;
                }
                if (checked) selected.add(row);
                else selected.remove(row);
                entry.setBackground(ui.shape(checked ? ui.tint : ui.surface, 18, checked ? ui.teal : ui.line));
                refresh();
            });
            ui.inline(entry, pick, 0);
            entry.setBackground(ui.shape(pick.isChecked() ? ui.tint : ui.surface, 18,
                    pick.isChecked() ? ui.teal : ui.line));
            entry.setFilterTouchesWhenObscured(true);
            entry.setOnClickListener(v -> pick.performClick());
            entry.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            ui.add(ui.body, entry, 12);
        }
        ui.bottom(review);
    }

    private void refresh() {
        review.setText(Strings.of(selected.isEmpty() ? "Choose a result to continue" : "Review " + quantity(selected.size(), "result")));
        enabled(review, !selected.isEmpty());
    }

    private void preview() {
        ui.start("Selection", activity::back);
        ui.inline(ui.nav, ui.link("Close", activity::closeReview), 5);
        ui.intro("Check your copy", "These are the only fields MEDIKA will include. Check that text and test names don’t identify you.");
        warning("Choose a trusted folder. A cloud provider may sync the encrypted ZIP. Keep the code separate.", false);
        List<Reading> included = new ArrayList<>();
        for (Reading r : report.readings) if (selected.contains(r)) {
            included.add(r);
            LinearLayout box = item(r, true);
            box.setBackground(ui.shape(ui.surface, 18, ui.line));
            ui.add(ui.body, box, 12);
        }
        ui.note(ui.body, "Saving or cancelling clears the review. Your code appears after a successful save.");
        ui.bottom(ui.primary("Save encrypted ZIP", () -> activity.export(report, included)));
    }
}
