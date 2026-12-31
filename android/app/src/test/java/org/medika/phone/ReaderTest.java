package com.medika.phone;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.graphics.Canvas;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.TextView;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.shadows.ShadowLooper;

import java.io.File;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.TimeUnit;

import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 36, qualifiers = "w412dp-h860dp-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class ReaderTest {
    public static final class Reader extends MEDIKAActivity {
        @Override protected void onCreate(Bundle state) {
            setTheme(android.R.style.Theme_Material_Light_NoActionBar);
            super.onCreate(state);
        }

        @Override Paper createPaper() {
            String folder = System.getProperty("medika.assets");
            if (folder == null) return super.createPaper();
            Typeface typeface = new Typeface.Builder(new File(folder, "Fraunces.ttf"))
                    .setFontVariationSettings("'wght' 530, 'opsz' 40, 'SOFT' 50").build();
            return new Paper(this, typeface);
        }

        @Override Library readLibrary() throws IOException {
            String path = System.getProperty("medika.glossary");
            return path == null ? super.readLibrary() : new Library(new FileInputStream(path));
        }

        @Override boolean supportsHealth() {
            return android.os.Build.VERSION.SDK_INT >= 36;
        }
    }

    private Reader app;
    private View root;

    private void ready(ActivityController<Reader> controller) {
        app = controller.setup().get();
        root = app.findViewById(android.R.id.content);
        ShadowLooper.idleMainLooper();
        assertTrue((app.getWindow().getAttributes().flags & WindowManager.LayoutParams.FLAG_SECURE) != 0);
    }

    private static View find(View node, String text) {
        if (node instanceof TextView && ((TextView) node).getText().toString().contains(text)
                || node.getContentDescription() != null && node.getContentDescription().toString().contains(text)) return node;
        if (node instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                View match = find(group.getChildAt(i), text);
                if (match != null) return match;
            }
        }
        return null;
    }

    private View require(String text) {
        View match = find(root, text);
        assertNotNull("Missing " + text, match);
        return match;
    }

    private void tap(String text) {
        View v = require(text);
        while (!v.isClickable()) v = (View) v.getParent();
        assertTrue(text, v.isEnabled());
        if (v instanceof android.widget.CheckBox checkbox) {
            boolean before = checkbox.isChecked();
            checkbox.performClick();
            assertNotEquals(text, before, checkbox.isChecked());
        } else assertTrue(text, v.performClick());
        ShadowLooper.idleMainLooper();
    }

    private void capture(String name) throws Exception {
        String output = System.getProperty("medika.frames");
        if (output == null) return;
        var metrics = app.getResources().getDisplayMetrics();
        var conf = app.getResources().getConfiguration();
        int width = Math.round(conf.screenWidthDp * metrics.density);
        int height = Math.round(conf.screenHeightDp * metrics.density);
        root.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY));
        root.layout(0, 0, width, height);
        Bitmap image = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        root.draw(new Canvas(image));
        try (FileOutputStream file = new FileOutputStream(new File(output, name + ".png"))) {
            assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, file));
        } finally {
            image.recycle();
        }
    }

    @Test public void exploreWithoutHealthAccess() throws Exception {
        try (ActivityController<Reader> c = Robolectric.buildActivity(Reader.class)) {
            ready(c);
            require("Understand your");
            capture("home");
            tap("Explore a sample. Ferritin");
            require("38 ng/mL");
            capture("ferritin");
            tap("Earlier result");
            tap("Earlier result");
            require("Jul 19, 2025");
            require("11 ng/mL");
            require("7 ng/mL lower than Jul 19, 2024");
            assertNull(find(root, "14 ng/mL higher"));
            capture("low");
            assertNull(find(root, "Choose results for Mac"));
            tap("Back to Sample results");
            tap("Tests with flags only");
            require("Hemoglobin");
            assertNull(find(root, "Glucose"));
            capture("flags");
            tap("Close sample");
            tap("107 definitions available offline");
            EditText input = (EditText) require("Search the test library");
            input.setText("718-7");
            capture("lookup");
            tap("Hemoglobin");
            require("READING GUIDE");
            require("ASK AT YOUR VISIT");
            capture("guide");
            Bundle saved = new Bundle();
            c.saveInstanceState(saved);
            assertTrue(saved.isEmpty());
        }
    }


    private void await(String text) throws InterruptedException {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(6);
        while (find(root, text) == null && System.nanoTime() < until) {
            ShadowLooper.idleMainLooper();
            Thread.sleep(10);
        }
        require(text);
    }

    private void loadReport() throws Exception {
        tap("Open a lab file");
        assertEquals(Intent.ACTION_OPEN_DOCUMENT, shadowOf(app).getNextStartedActivityForResult().intent.getAction());
        Uri uri = Uri.parse("content://test.documents/synthetic");
        String input = LabImportTest.bundle(LabImportTest.PATIENT, LabImportTest.FIRST, LabImportTest.THIRD);
        shadowOf(app.getContentResolver()).registerInputStreamSupplier(uri,
                () -> new ByteArrayInputStream(input.getBytes(StandardCharsets.UTF_8)));
        app.onActivityResult(MEDIKAActivity.OPEN, Activity.RESULT_OK, new Intent().setData(uri));
        await("Your lab results");
    }

    @Test public void protectedSaveUsesOnlyChosenRows() throws Exception {
        try (ActivityController<Reader> c = Robolectric.buildActivity(Reader.class)) {
            ready(c);
            loadReport();
            assertNull(find(root, "Private Name"));
            assertNull(find(root, "Private Clinic"));
            tap("Choose results for Mac");
            assertFalse(require("Choose a result to continue").isEnabled());
            tap("Include Ferritin, 11.50");
            capture("choose");
            tap("Review 1 result");
            require("11.50 ng/mL");
            assertNull(find(root, "38 ng/mL"));
            capture("check");
            tap("Save encrypted ZIP");
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(6);
            while (shadowOf(app).peekNextStartedActivityForResult() == null && System.nanoTime() < until) {
                ShadowLooper.idleMainLooper();
                Thread.sleep(10);
            }
            var save = shadowOf(app).getNextStartedActivityForResult();
            assertNotNull(save);
            assertEquals(Intent.ACTION_CREATE_DOCUMENT, save.intent.getAction());
            assertEquals("application/zip", save.intent.getType());
            assertEquals("MEDIKA.zip", save.intent.getStringExtra(Intent.EXTRA_TITLE));
            assertNull(save.intent.getClipData());
            assertEquals(1, save.intent.getExtras().size());
            assertNull(find(root, "11.50 ng/mL"));
            c.pause().stop().restart().start().resume();
            Uri output = Uri.parse("content://test.documents/out");
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            shadowOf(app.getContentResolver()).registerOutputStreamSupplier(output, () -> bytes);
            app.onActivityResult(MEDIKAActivity.SAVE, Activity.RESULT_OK, new Intent().setData(output));
            await("Encrypted file saved");
            assertTrue(bytes.size() > 64);
            assertFalse(bytes.toString("ISO-8859-1").contains("Ferritin"));
            String password = ((TextView) require("-\n")).getText().toString().replace("\n", "");
            String csv = TransferTest.unzip(bytes.toByteArray(), password);
            assertTrue(csv.contains("11.50"));
            assertFalse(csv.contains("\"38\""));
            assertFalse(csv.contains("Private"));
            c.pause().stop().restart().start().resume();
            require("Understand your");
            assertNull(find(root, "YOUR FILE CODE"));
            assertNull(find(root, password.substring(0, 5)));
        }
    }

    @Test public void privacyAndPermissionDenial() throws Exception {
        try (ActivityController<Reader> c = Robolectric.buildActivity(Reader.class)) {
            ready(c);
            tap("Privacy");
            capture("privacy");
            require("No password recovery");
            tap(Strings.of("Back to MEDIKA"));
            tap("Choose Health Connect data");
            capture("consent");
            app.onRequestPermissionsResult(MEDIKAActivity.ACCESS, new String[]{MEDIKAActivity.HEALTH_PERMISSION},
                    new int[]{PackageManager.PERMISSION_DENIED});
            require("No lab access granted");
            tap("107 definitions available offline");
            require("Search the test library");
        }
    }

    @Test public void inactiveReportIsDiscarded() throws Exception {
        try (ActivityController<Reader> c = Robolectric.buildActivity(Reader.class)) {
            ready(c);
            loadReport();
            tap("Choose results for Mac");
            tap("Include Ferritin, 11.50");
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMinutes(5).plusSeconds(1));
            assertNull(find(root, "11.50"));
            assertNull(find(root, "Review 1 result"));
            require("Review closed");
            loadReport();
            c.pause().stop().restart().start().resume();
            assertNull(find(root, "Your lab results"));
            require("Understand your");
        }
    }

    @Test @Config(sdk = 26, qualifiers = "w320dp-h570dp-mdpi")
    public void olderPhoneCanReviewFilesWithoutHealthConnect() throws Exception {
        try (ActivityController<Reader> c = Robolectric.buildActivity(Reader.class)) {
            ready(c);
            assertNull(find(root, "Choose Health Connect data"));
            require("Health Connect labs need");
            capture("compact");
            loadReport();
            tap("Ferritin");
            tap("Earlier result");
            require("11.50 ng/mL");
            capture("compactResult");
        }
    }

    @Test @Config(qualifiers = "w360dp-h750dp-night-xhdpi")
    public void nightThemeAndLargeText() throws Exception {
        org.robolectric.RuntimeEnvironment.setFontScale(1.35f);
        try (ActivityController<Reader> c = Robolectric.buildActivity(Reader.class)) {
            ready(c);
            capture("night");
            tap("Explore a sample. Ferritin");
            require("Normal");
            capture("nightResult");
            tap("Earlier result");
            require("Jan 17, 2026");
        }
    }
}
