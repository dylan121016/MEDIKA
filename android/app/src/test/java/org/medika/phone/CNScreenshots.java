package com.medika.phone;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.TextView;

import org.junit.AfterClass;
import org.junit.BeforeClass;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.shadows.ShadowLooper;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.TimeUnit;

import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;

/** Native Android framework renders of the Chinese README screens. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 36, qualifiers = "w412dp-h860dp-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class CNScreenshots {
    @BeforeClass public static void chinese() {
        System.setProperty("medika.zh", "true");
        Locale.setDefault(Locale.SIMPLIFIED_CHINESE);
    }

    @AfterClass public static void restore() {
        System.clearProperty("medika.zh");
        Locale.setDefault(Locale.ENGLISH);
    }

    private ReaderTest.Reader app;
    private View root;

    private void ready(ActivityController<ReaderTest.Reader> controller) {
        app = controller.setup().get();
        root = app.findViewById(android.R.id.content);
        ShadowLooper.idleMainLooper();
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
        if (v instanceof CheckBox checkbox) checkbox.performClick();
        else assertTrue(text, v.performClick());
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

    private void await(String text) throws InterruptedException {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(6);
        while (find(root, text) == null && System.nanoTime() < until) {
            ShadowLooper.idleMainLooper();
            Thread.sleep(10);
        }
        require(text);
    }

    private void loadReport() throws Exception {
        tap(Strings.of("Open a lab file"));
        Uri uri = Uri.parse("content://test.documents/synthetic-cn");
        String input = LabImportTest.bundle(LabImportTest.PATIENT, LabImportTest.FIRST, LabImportTest.THIRD);
        shadowOf(app.getContentResolver()).registerInputStreamSupplier(uri,
                () -> new ByteArrayInputStream(input.getBytes(StandardCharsets.UTF_8)));
        app.onActivityResult(MEDIKAActivity.OPEN, Activity.RESULT_OK, new Intent().setData(uri));
        await(Strings.of("Your lab results"));
    }

    @Test public void home() throws Exception {
        try (ActivityController<ReaderTest.Reader> c = Robolectric.buildActivity(ReaderTest.Reader.class)) {
            ready(c);
            capture("cn-home");
        }
    }

    @Test public void guide() throws Exception {
        try (ActivityController<ReaderTest.Reader> c = Robolectric.buildActivity(ReaderTest.Reader.class)) {
            ready(c);
            tap(Strings.of("107 definitions available offline"));
            EditText input = (EditText) require(Strings.of("Search the test library"));
            input.setText("718-7");
            tap(Strings.of("Hemoglobin"));
            require(Strings.of("READING GUIDE"));
            capture("cn-guide");
        }
    }

    @Test public void low() throws Exception {
        try (ActivityController<ReaderTest.Reader> c = Robolectric.buildActivity(ReaderTest.Reader.class)) {
            ready(c);
            tap(Strings.of("Explore a sample. Ferritin, 38 nanograms per milliliter. One earlier value was low."));
            tap(Strings.of("Earlier result"));
            tap(Strings.of("Earlier result"));
            require(Strings.of("11 ng/mL"));
            capture("cn-low");
        }
    }

    @Test public void check() throws Exception {
        try (ActivityController<ReaderTest.Reader> c = Robolectric.buildActivity(ReaderTest.Reader.class)) {
            ready(c);
            loadReport();
            tap(Strings.of("Choose results for Mac"));
            tap(Strings.of("Include Ferritin, 11.50"));
            tap(Strings.of("Review 1 result"));
            require(Strings.of("11.50 ng/mL"));
            capture("cn-check");
        }
    }
}
