package com.medika.phone;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** One read of one source. A fresh import always replaces the whole session. */
final class Results {
    final List<Reading> readings;
    final List<Reading.Series> series;
    final int skipped;
    final boolean sample;
    final String source;

    Results(List<Reading> rows, int skipped, boolean sample, String source) {
        this.skipped = skipped;
        this.sample = sample;
        this.source = source;
        List<Reading> sorted = new ArrayList<>(rows);
        sorted.sort((a, b) -> {
            if (a.date == null && b.date == null) return 0;
            if (a.date == null) return 1;
            if (b.date == null) return -1;
            return b.date.compareTo(a.date);
        });
        readings = Collections.unmodifiableList(sorted);
        Map<String, List<Reading>> groups = new LinkedHashMap<>();
        for (Reading row : readings) groups.computeIfAbsent(row.group(), ignored -> new ArrayList<>()).add(row);
        List<Reading.Series> items = new ArrayList<>();
        for (List<Reading> list : groups.values()) items.add(new Reading.Series(list));
        series = Collections.unmodifiableList(items);
    }
}
