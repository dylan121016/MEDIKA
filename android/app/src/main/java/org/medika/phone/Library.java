package com.medika.phone;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.Strictness;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** The same bundled, human-written explanations used on iPhone. No lookups leave the app. */
final class Library {
    static final class Guide {
        String title, insight, question, detail, url, checked;
    }
    static final class Test {
        String title, what;
        String[] names, codes;
        Guide guide;

        boolean matches(String text) {
            String query = fold(text);
            if (fold(title).contains(query)) return true;
            for (String name : names) if (fold(name).contains(query)) return true;
            for (String code : codes) if (code.contains(query)) return true;
            return false;
        }
    }

    private final Map<String, Test> names = new HashMap<>();
    private final Map<String, Test> codes = new HashMap<>();
    final List<Test> tests;

    Library(InputStream input) throws IOException {
        Gson gson = new GsonBuilder().setStrictness(Strictness.STRICT).create();
        ArrayList<Test> all = new ArrayList<>();
        try (InputStreamReader reader = new InputStreamReader(input, StandardCharsets.UTF_8)) {
            for (Test test : gson.fromJson(reader, Test[].class)) {
                all.add(test);
                index(names, fold(test.title), test);
                for (String name : test.names) index(names, fold(name), test);
                for (String code : test.codes) index(codes, code, test);
            }
        }
        all.sort((a, b) -> a.title.compareToIgnoreCase(b.title));
        tests = Collections.unmodifiableList(all);
    }

    private static void index(Map<String, Test> into, String key, Test item) {
        if (key.isEmpty()) return;
        // Never resolve an ambiguous alias by whichever entry happened to come last.
        if (into.containsKey(key) && into.get(key) != item) into.put(key, null);
        else into.put(key, item);
    }

    static String fold(String text) {
        return Normalizer.normalize(text, Normalizer.Form.NFKC)
                .toLowerCase(Locale.ROOT).trim().replaceAll("\\s+", " ");
    }

    Test find(String title, String loinc) {
        Test byName = names.get(fold(title));
        if (loinc.isEmpty()) return byName;
        Test byCode = codes.get(loinc);
        if (byCode == null || (byName != null && byName != byCode)) return null;
        return byCode;
    }

    boolean conflicting(String title, String loinc) {
        Test a = names.get(fold(title)), b = codes.get(loinc);
        return a != null && b != null && a != b;
    }
}
