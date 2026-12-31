package com.medika.phone;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;

final class Example {
    static Results family() {
        String[] dates = {"2023-07-19", "2024-07-19", "2025-07-19", "2026-01-17", "2026-08-06"};
        List<Reading> rows = new ArrayList<>();
        add(rows, dates, "Ferritin", "2276-4", "ng/mL", "15–150", "NNLNN",
                "34", "18", "11", "24", "38");
        add(rows, dates, "Hemoglobin", "718-7", "g/dL", "11.7–15.5", "NNLNN",
                "13.1", "12.4", "11.6", "12.5", "13");
        add(rows, dates, "Glucose", "2345-7", "mg/dL", "65–99", "NNNNN",
                "86", "90", "84", "88", "87");
        rows.add(new Reading("C-reactive protein", "1988-5", "<0.3", "mg/dL", "≤ 0.5", "N",
                "final", LocalDate.parse(dates[4]), null));
        return new Results(rows, 0, true, "Sample report");
    }

    private static void add(List<Reading> rows, String[] days, String title, String code, String unit,
                            String range, String flags, String... values) {
        for (int i = 0; i < values.length; i++) {
            rows.add(new Reading(title, code, values[i], unit, range, flags.substring(i, i + 1),
                    "final", LocalDate.parse(days[i]), new BigDecimal(values[i])));
        }
    }
}
