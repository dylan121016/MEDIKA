package com.medika.phone;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** A result safe to keep in this session. No patient, source IDs, notes or attachments. */
final class Reading {
    final String title, loinc, value, unit, range, flag, status;
    final LocalDate date;
    final BigDecimal number;

    Reading(String title, String loinc, String value, String unit, String range, String flag,
            String status, LocalDate date, BigDecimal number) {
        this.title = title;
        this.loinc = loinc;
        this.value = value;
        this.unit = unit;
        this.range = range;
        this.flag = flag;
        this.status = status;
        this.date = date;
        this.number = number;
    }

    String result() {
        return value + (unit.isEmpty() ? "" : " " + unit);
    }

    String when() {
        return date == null ? "Date missing" : date.format(DateTimeFormatter.ofPattern("MMM d, uuuu", Locale.US));
    }

    String flagLabel() {
        switch (flag) {
            case "H": return "High";
            case "L": return "Low";
            case "HH": return "Critical high";
            case "LL": return "Critical low";
            case "A": return "Abnormal";
            case "AA": return "Critical";
            case "N": return "Normal";
            default: return "";
        }
    }

    boolean flagged() {
        return !flag.isEmpty() && !flag.equals("N");
    }

    boolean critical() {
        return flag.length() == 2;
    }

    String group() {
        // A similar name alone cannot establish equivalence. Keep different
        // codes and result units separate, including units that differ by case.
        return (loinc.isEmpty() ? "text:" + Library.fold(title) : "loinc:" + loinc) + "\n" + unit;
    }

    static final class Series {
        final List<Reading> latestFirst;
        final List<Reading> plot;
        final Reading latest;
        final int flagged;

        Series(List<Reading> items) {
            List<Reading> readings = new ArrayList<>(items);
            readings.sort((a, b) -> {
                if (a.date == b.date) return 0;
                if (a.date == null) return 1;
                if (b.date == null) return -1;
                return b.date.compareTo(a.date);
            });
            latest = readings.get(0);
            latestFirst = Collections.unmodifiableList(readings);
            boolean comparable = readings.size() > 1 && !latest.unit.isEmpty() && !latest.loinc.isEmpty();
            Set<LocalDate> dates = new HashSet<>();
            int n = 0;
            for (Reading r : readings) {
                if (r.flagged()) n++;
                // Do not silently skip limited, provisional or conflicting results.
                if (!latest.group().equals(r.group()) || r.date == null || !dates.add(r.date)
                        || r.number == null || !"final".equals(r.status)) comparable = false;
            }
            flagged = n;
            plot = comparable ? latestFirst : Collections.emptyList();
        }

        String change(int position) {
            if (plot.isEmpty()) return "";
            if (position + 1 == plot.size()) return "Earliest result in this report";
            Reading previous = plot.get(position + 1);
            BigDecimal delta = plot.get(position).number.subtract(previous.number).stripTrailingZeros();
            String difference = delta.signum() == 0 ? "Unchanged"
                    : delta.abs().toPlainString() + " " + latest.unit + (delta.signum() < 0 ? " lower" : " higher");
            return difference + (delta.signum() == 0 ? " since " : " than ") + previous.when();
        }
    }
}
