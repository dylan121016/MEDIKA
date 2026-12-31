package com.medika.phone;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ext.SdkExtensions;
import android.view.Gravity;
import android.view.inputmethod.InputMethodManager;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Deque;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.function.Consumer;

/** No database, open file grants, export history or server. A single foreground review. */
public class MEDIKAActivity extends Activity {
    static final String HEALTH_PERMISSION = "android.permission.health.READ_MEDICAL_DATA_LABORATORY_RESULTS";
    static final int OPEN = 40, SAVE = 41, ACCESS = 42;
    private static final long IDLE_MS = 5 * 60_000L;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Deque<Runnable> pages = new ArrayDeque<>();
    private final Runnable timeout = () -> clear("Review closed after five minutes of inactivity.");
    private volatile int generation;
    private volatile boolean destroyed;
    private boolean pendingSave;
    private Transfer transfer;
    private Paper ui;
    private Library library;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(null);
        ui = createPaper();
        try {
            library = readLibrary();
        } catch (IOException | RuntimeException unavailable) {
            ui.start("MEDIKA", this::finish);
            ui.intro("Library unavailable", "Install a complete copy of MEDIKA to open the offline test library.");
            return;
        }
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        }
        clear(null);
    }

    Paper createPaper() { return new Paper(this, Paper.editor(this)); }

    Library readLibrary() throws IOException {
        return new Library(getAssets().open("LabGlossary.json"));
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        // Never put health data, a file URI, a search query, selection or code in saved state.
        state.clear();
    }

    @Override public void onUserInteraction() {
        super.onUserInteraction();
        renew();
    }

    private void renew() {
        handler.removeCallbacks(timeout);
        if (pages.size() > 1 || transfer != null) handler.postDelayed(timeout, IDLE_MS);
    }

    @Override protected void onStop() {
        if (library != null && !pendingSave) clear(null);
        super.onStop();
    }

    @Override protected void onDestroy() {
        destroyed = true;
        generation++;
        pages.clear();
        eraseTransfer();
        handler.removeCallbacksAndMessages(null);
        worker.shutdownNow();
        super.onDestroy();
    }

    @Override @SuppressWarnings("deprecation") public void onBackPressed() { back(); }

    private void eraseTransfer() {
        pendingSave = false;
        if (transfer != null) transfer.close();
        transfer = null;
    }

    private void clear(String message) {
        eraseTransfer();
        pages.clear();
        show(() -> home(message));
    }

    void show(Runnable page) {
        pages.push(page);
        render();
    }

    void back() {
        if (pages.size() <= 1) {
            finish();
            return;
        }
        eraseTransfer();
        pages.pop();
        render();
    }

    private void render() {
        generation++;
        InputMethodManager keyboard = getSystemService(InputMethodManager.class);
        if (keyboard != null) keyboard.hideSoftInputFromWindow(ui.shell.getWindowToken(), 0);
        pages.element().run();
        renew();
    }

    private void home(String message) {
        ui.start("MEDIKA", null);
        ui.inline(ui.nav, ui.link("Privacy", () -> show(() -> {
            ui.start("MEDIKA", this::back);
            PrivacyActivity.explain(ui);
        })), 6);
        if (message != null) {
            TextView notice = ui.text(message, 15, ui.clay, true);
            notice.setBackground(ui.shape(ui.peach, 15, 0));
            ui.pad(notice, 14, 12);
            ui.add(ui.body, notice, 0);
            ui.add(ui.body, ui.col(), 16);
            notice.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);
        }
        ui.intro("Understand your\nlab results.", "Look up a test or see what changed between reports. All on this phone.");
        Results example = Example.family();
        LinearLayout hero = ui.group(Paper.HERO, ui.compact ? 16 : 20);
        LinearLayout label = ui.row();
        ui.expand(label, ui.label("SAMPLE RESULT", 0xffb8b3a5));
        ui.inline(label, ui.text("↗", 18, Paper.WHITE, false), 8);
        ui.add(hero, label, 0);
        LinearLayout head = ui.stacking ? ui.col() : ui.row();
        TextView name = ui.heading("Ferritin", 27);
        name.setTextColor(Paper.WHITE);
        if (ui.stacking) ui.add(head, name, 0); else ui.expand(head, name);
        ui.inline(head, ui.text("38 ng/mL", 19, Paper.WHITE, true), ui.stacking ? 0 : 6);
        ui.add(hero, head, 6);
        ui.add(hero, ui.text("A measure of your iron stores.", 15, 0xffe8e8e6, false), 4);
        ui.add(hero, new Trend(ui, example.series.get(0), true, null), 8);
        ui.add(hero, ui.text("◆  The diamond marks a low result.", 13, 0xffd5a35a, true), 4);
        hero.setContentDescription(Strings.of("Explore a sample. Ferritin, 38 nanograms per milliliter. One earlier value was low."));
        ui.action(hero, () -> new Review(this, ui, library, example).openFirst(), Paper.HERO, 23, 0);
        ui.add(ui.body, hero, ui.compact ? 14 : 20);
        actionRow("Look up a test", library.tests.size() + " definitions available offline",
                () -> new Lookup(this, ui, library).open());
        actionRow("Open a lab file", "FHIR JSON from a portal or MEDIKA", this::chooseFile);
        boolean health = supportsHealth();
        if (health) ui.bottom(ui.primary("Choose Health Connect data", () -> show(this::consent)));
        else {
            ui.note(ui.body, "Health Connect labs need Android 14 with the medical records update or later. You can still use a FHIR file.");
            ui.bottom(ui.primary("Explore a sample", () -> review(example)));
        }
        if (health) ui.add(ui.body, ui.link("Explore a sample", () -> review(example)), 6);
    }

    void actionRow(String title, String detail, Runnable action) {
        LinearLayout tile = ui.row();
        ui.pad(tile, 15, 13);
        LinearLayout words = ui.col();
        ui.add(words, ui.text(title, 17, ui.teal, true), 0);
        ui.add(words, ui.text(detail, 14, ui.quiet, false), 4);
        ui.expand(tile, words);
        ui.inline(tile, ui.text("›", 25, ui.teal, false), 10);
        tile.setContentDescription(title + ". " + detail);
        ui.action(tile, action, ui.surface, 17, ui.line);
        ui.add(ui.body, tile, 11);
    }

    void review(Results results) {
        new Review(this, ui, library, results).open();
    }

    private void chooseFile() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("*/*").putExtra(Intent.EXTRA_MIME_TYPES,
                        new String[]{"application/json", "application/fhir+json", "text/json", "text/plain", "application/octet-stream"});
        try {
            startActivityForResult(intent, OPEN);
        } catch (RuntimeException ignored) {
            clear("There’s no file picker available on this device.");
        }
    }

    boolean supportsHealth() {
        if (Build.VERSION.SDK_INT < 34) return false;
        if (Build.VERSION.SDK_INT < 36 && SdkExtensions.getExtensionVersion(34) < 16) return false;
        try {
            getPackageManager().getPermissionInfo(HEALTH_PERMISSION, 0);
            return true;
        } catch (PackageManager.NameNotFoundException | RuntimeException ignored) {
            return false;
        }
    }

    private void consent() {
        ui.start("MEDIKA", this::back);
        ui.intro("Read your labs", "You decide which source to open. You can stop at any time.");
        LinearLayout detail = ui.group(ui.tint, 18);
        ui.add(detail, ui.heading("Read access only", 23), 0);
        ui.add(detail, ui.text("MEDIKA asks Health Connect for lab results. Other health categories stay private.", 16, ui.ink, false), 8);
        ui.add(detail, ui.text("Review results in memory. Leaving the app clears them. Only values you select can be saved in an encrypted file.", 16, ui.ink, false), 11);
        ui.add(ui.body, detail, 20);
        ui.note(ui.body, "If you don’t see a test, check the original report. Availability depends on your device, providers and permissions.");
        ui.add(ui.body, ui.link("How privacy works", () -> show(() -> {
            ui.start("Lab access", this::back);
            PrivacyActivity.explain(ui);
        })), 8);
        ui.bottom(ui.primary("Continue to Health Connect", this::requestHealth));
    }

    private void requestHealth() {
        if (!supportsHealth()) {
            clear(HealthBridge.FAILED);
            return;
        }
        if (checkSelfPermission(HEALTH_PERMISSION) == PackageManager.PERMISSION_GRANTED) sources();
        else {
            try {
                requestPermissions(new String[]{HEALTH_PERMISSION}, ACCESS);
            } catch (RuntimeException ignored) {
                clear(HealthBridge.FAILED);
            }
        }
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(request, permissions, grants);
        if (request != ACCESS || destroyed || library == null) return;
        if (grants.length == 1 && grants[0] == PackageManager.PERMISSION_GRANTED
                && checkSelfPermission(HEALTH_PERMISSION) == PackageManager.PERMISSION_GRANTED) sources();
        else clear("No lab access granted. You can look up a test or open a file without granting access.");
    }

    private void sources() {
        if (Build.VERSION.SDK_INT < 34) return;
        loading("Checking available sources…");
        int id = generation;
        try {
            health(id).sources(available -> deliver(id, () -> {
                pages.pop();
                show(() -> chooseSource(available));
            }));
        } catch (RuntimeException | LinkageError ignored) {
            clear(HealthBridge.FAILED);
        }
    }

    private void chooseSource(List<Source> available) {
        ui.start("MEDIKA", () -> clear(null));
        ui.intro("Choose one source", "MEDIKA keeps results from different sources separate. Choose the provider and app you recognize.");
        for (Source source : available) actionRow(source.title, source.publisher, () -> readHealth(source));
    }

    private void readHealth(Source source) {
        if (Build.VERSION.SDK_INT < 34) return;
        loading("Reading lab results…");
        int id = generation;
        try {
            health(id).results(source, library, result -> deliver(id, () -> opened(result)));
        } catch (RuntimeException | LinkageError ignored) {
            clear(HealthBridge.FAILED);
        }
    }

    @android.annotation.TargetApi(36)
    private HealthBridge health(int id) {
        return new HealthBridge(this, task -> {
            if (!active(id)) return;
            try {
                worker.execute(task);
            } catch (RejectedExecutionException ignored) {
                // This activity has closed.
            }
        }, () -> active(id), error -> deliver(id, () -> clear(error)));
    }

    private void opened(Results result) {
        clear(null);
        review(result);
    }

    void closeReview() { clear(null); }

    private boolean active(int id) { return !destroyed && generation == id; }

    private void deliver(int id, Runnable action) {
        handler.post(() -> { if (active(id)) action.run(); });
    }

    private void loading(String title) {
        show(() -> {
            ui.start("MEDIKA", () -> clear(null));
            ui.intro(title, "This stays on your phone.");
        });
    }

    void export(Results from, List<Reading> rows) {
        List<Reading> checked = new ArrayList<>(rows);
        loading("Protecting your selection…");
        int id = generation;
        worker.execute(() -> {
            try {
                Transfer file = Transfer.prepare(from, checked);
                handler.post(() -> {
                    if (!active(id)) file.close();
                    else chooseDestination(file);
                });
            } catch (Document.Problem e) {
                deliver(id, () -> failExport(e.getMessage()));
            } catch (IOException | RuntimeException e) {
                deliver(id, () -> failExport("MEDIKA couldn’t protect this file. No results were saved."));
            }
        });
    }

    private void failExport(String message) {
        pages.pop();
        show(() -> {
            ui.start("Selection", this::back);
            ui.intro("Can’t save this selection", message);
            ui.bottom(ui.primary("Review selection", this::back));
        });
    }

    private void chooseDestination(Transfer file) {
        // Discard plaintext selections before handing over to the system picker.
        clear(null);
        transfer = file;
        pendingSave = true;
        renew();
        try {
            startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/zip").putExtra(Intent.EXTRA_TITLE, "MEDIKA.zip"), SAVE);
        } catch (RuntimeException ignored) {
            clear("No file picker is available. Nothing was saved.");
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (destroyed || library == null || request != OPEN && request != SAVE) return;
        boolean saving = request == SAVE;
        pendingSave = false;
        if (result != RESULT_OK || data == null) {
            clear(saving ? "Save cancelled. The review was cleared." : null);
            return;
        }
        Uri uri = data.getData();
        if (uri == null || !ContentResolver.SCHEME_CONTENT.equals(uri.getScheme())) {
            clear("Choose a document in the system file picker.");
            return;
        }
        if (saving && transfer == null) {
            clear("The review expired. Remove any empty file and start again.");
            return;
        }
        loading(saving ? "Saving the encrypted copy…" : "Checking your file…");
        int id = generation;
        byte[] encrypted = saving ? transfer.encryptedCopy() : null;
        worker.execute(() -> {
            try {
                if (encrypted == null) {
                    try (InputStream stream = getContentResolver().openInputStream(uri)) {
                        Results read = LabImport.file(Document.read(stream), library);
                        deliver(id, () -> opened(read));
                    }
                } else {
                    try (OutputStream doc = getContentResolver().openOutputStream(uri, "wt")) {
                        if (doc == null || !active(id)) throw new IOException();
                        doc.write(encrypted);
                    }
                    deliver(id, this::saved);
                }
            } catch (Document.Problem e) {
                deliver(id, () -> clear(e.getMessage()));
            } catch (IOException | RuntimeException ignored) {
                deliver(id, () -> clear(saving ? "Save failed. Delete any partial file and try again."
                        : "MEDIKA couldn’t open this file. Choose a readable FHIR JSON file."));
            } finally {
                if (encrypted != null) Arrays.fill(encrypted, (byte) 0);
            }
        });
    }

    private void saved() {
        pages.pop();
        show(() -> {
            ui.start("MEDIKA", this::closeReview);
            ui.intro("Encrypted file saved", "Keep the code separate from the ZIP. This is the only time MEDIKA will show it.");
            LinearLayout secret = ui.group(Paper.HERO, 18);
            ui.add(secret, ui.label("YOUR FILE CODE", Paper.MINT), 0);
            TextView key = ui.text(transfer.displayCode().replaceFirst("^(.{11})-", "$1-\n"), 23, Paper.WHITE, true);
            key.setTextDirection(android.view.View.TEXT_DIRECTION_LTR);
            key.setTypeface(android.graphics.Typeface.MONOSPACE);
            key.setLetterSpacing(.025f);
            key.setTextIsSelectable(false);
            ui.add(secret, key, 12);
            ui.add(secret, ui.text("Include all three dashes.", 14, 0xff9a9a9a, false), 10);
            ui.add(ui.body, secret, 22);
            ui.add(ui.body, ui.heading("On your Mac", 23), 24);
            ui.add(ui.body, ui.text("Add MEDIKA.zip to the correct person’s records. Type the code and check each result before accepting it.", 16, ui.ink, false), 9);
            ui.note(ui.body, "Write down this code before leaving. Closing MEDIKA or five minutes of inactivity clears the code.");
            ui.bottom(ui.primary("Done and clear code", this::closeReview));
        });
    }
}
