package com.medika.phone;

import android.app.Activity;
import android.os.Bundle;
import android.widget.LinearLayout;

/** Shown both from MEDIKA and from Android's Health Connect permission screen. */
public final class PrivacyActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Paper ui = new Paper(this, Paper.editor(this));
        ui.start("MEDIKA", this::finish);
        explain(ui);
    }

    static void explain(Paper ui) {
        ui.intro("Your data, your choice.", "MEDIKA for Android works without a network permission, account or analytics.");
        item(ui, "You decide what to open",
                "Choose one FHIR file or grant read access to lab results in Health Connect. MEDIKA reads one selected source while the app is open. It never adds to Health Connect. Change access in Android settings at any time.");
        item(ui, "A temporary review",
                "MEDIKA keeps your results and searches in memory. Closing a report, leaving MEDIKA or five minutes of inactivity clears it. During a save, the encrypted file and its code wait for the file picker. Android may close MEDIKA while you’re away.");
        item(ui, "A copy for your Mac",
                "An export includes only the test fields you review. Text can still identify you. Save the encrypted ZIP to a location you trust. The provider you choose may sync files off this device. Anyone with both the ZIP and code can read it.");
        item(ui, "No password recovery",
                "The code appears after saving. Keep it separate from the file. MEDIKA can’t retrieve it after you leave. Close this app when you’re done. Keyboard apps, accessibility services and file providers have their own privacy settings.");
        item(ui, "Read the original report",
                "MEDIKA can miss tests, flags or changes. It provides information to help you talk with your clinician. For a possible emergency, call local emergency services now.");
    }

    private static void item(Paper ui, String title, String description) {
        LinearLayout box = ui.group(ui.surface, 17);
        ui.add(box, ui.heading(title, 21), 0);
        ui.add(box, ui.text(description, 16, ui.quiet, false), 8);
        ui.add(ui.body, box, 13);
    }
}
