package com.medika.phone;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.math.BigDecimal;
import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.regex.Pattern;

import static com.medika.phone.Document.Problem;
import static com.medika.phone.Document.invalid;
import static com.medika.phone.LabImport.list;
import static com.medika.phone.LabImport.object;
import static com.medika.phone.LabImport.optional;
import static com.medika.phone.LabImport.text;

/** A deliberately small subset of Observation and component. No inferred units, ranges, flags or dates. */
final class Observation {
    private static final String LOINC = "http://loinc.org";
    private static final String INTERPRETATION = "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation";
    private static final Pattern UNSAFE = Pattern.compile("[\\p{Cc}\\p{Cf}\\p{Cs}\\p{Zl}\\p{Zp}]");

    static Reading read(JsonObject parent, JsonObject obs, String status) throws Problem {
        JsonObject code = optional(obs, "code");
        String name = label(code), loinc = "";
        for (JsonElement element : list(code, "coding")) {
            JsonObject coding = object(element);
            if (LOINC.equals(text(coding, "system"))) {
                String id = text(coding, "code");
                if (!id.matches("[0-9]{1,7}-[0-9]") || !loinc.isEmpty() && !loinc.equals(id)) return null;
                loinc = id;
            }
        }
        if (name.isEmpty() && !loinc.isEmpty()) name = "LOINC " + loinc;
        if (!valid(name, 90) || obs.has("dataAbsentReason")) return null;

        int values = 0;
        for (String key : obs.keySet()) if (key.startsWith("value")) values++;
        if (values != 1) return null;
        String result, unit = "";
        BigDecimal number = null;
        if (obs.has("valueQuantity")) {
            JsonObject quantity = object(obs.get("valueQuantity"));
            BigDecimal measured = decimal(quantity);
            String comparator = text(quantity, "comparator");
            if (measured == null || !comparator.matches("|<|>|<=|>=")) return null;
            if (comparator.isEmpty()) number = measured;
            result = comparator + measured.toPlainString();
            unit = unit(quantity);
        } else if (obs.has("valueString")) {
            result = text(obs, "valueString");
        } else if (obs.has("valueCodeableConcept")) {
            result = label(object(obs.get("valueCodeableConcept")));
        } else return null;

        String range = range(obs, unit);
        if (!valid(result, 300) || !unit.isEmpty() && !valid(unit, 80)
                || !range.isEmpty() && !valid(range, 200)) return null;

        String flag = "";
        for (JsonElement entry : list(obs, "interpretation")) {
            for (JsonElement c : list(object(entry), "coding")) {
                JsonObject coding = object(c);
                if (!INTERPRETATION.equals(text(coding, "system"))) continue;
                String value = text(coding, "code");
                if (!value.matches("H|L|HH|LL|AA|A|N")) continue;
                if (!flag.isEmpty() && !flag.equals(value)) return null;
                flag = value;
            }
        }
        return new Reading(name, loinc, result, unit, range, flag, status, date(parent), number);
    }

    private static boolean valid(String value, int max) {
        return value.length() <= max && !value.trim().isEmpty() && value.trim().equals(value)
                && !UNSAFE.matcher(value).find();
    }

    private static String label(JsonObject concept) throws Problem {
        String result = text(concept, "text");
        if (!result.isEmpty()) return result;
        for (JsonElement code : list(concept, "coding")) {
            String display = text(object(code), "display");
            if (!display.isEmpty()) return display;
        }
        return "";
    }

    private static BigDecimal decimal(JsonObject quantity) {
        JsonElement value = quantity.get("value");
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber()) return null;
        BigDecimal number = value.getAsBigDecimal();
        // Numbers round-tripped to the Mac must fit ordinary decimal lab values.
        if (number.precision() > 15 || number.scale() < -12 || number.scale() > 15) return null;
        return number;
    }

    private static String unit(JsonObject quantity) throws Problem {
        String display = text(quantity, "unit");
        if (display.isEmpty() && text(quantity, "system").equals("http://unitsofmeasure.org")) {
            display = text(quantity, "code");
        }
        return display;
    }

    private static String range(JsonObject obs, String unit) throws Problem {
        JsonArray ranges = list(obs, "referenceRange");
        if (ranges.size() != 1) return "";
        JsonObject range = object(ranges.get(0));
        // Do not choose an age/sex-specific or therapeutic interval for someone.
        if (range.has("age") || range.has("appliesTo") || range.has("type")) return "";
        String note = text(range, "text");
        if (!note.isEmpty()) return note;
        JsonObject low = optional(range, "low"), high = optional(range, "high");
        BigDecimal a = decimal(low), b = decimal(high);
        if (a == null && b == null || low.has("comparator") || high.has("comparator")) return "";
        if (!unit(low).isEmpty() && !unit(low).equals(unit) || !unit(high).isEmpty() && !unit(high).equals(unit)) return "";
        if (range.has("low") && a == null || range.has("high") && b == null) return "";
        if (a == null) return "≤ " + b.toPlainString();
        if (b == null) return "≥ " + a.toPlainString();
        return a.compareTo(b) > 0 ? "" : a.toPlainString() + "–" + b.toPlainString();
    }

    private static LocalDate date(JsonObject parent) throws Problem {
        String stamp = text(parent, "effectiveDateTime");
        if (parent.has("effectiveInstant")) {
            if (!stamp.isEmpty()) throw invalid();
            stamp = text(parent, "effectiveInstant");
        }
        // "issued" is when the report was released, and partial dates are not a test day.
        if (stamp.isEmpty() || stamp.matches("[0-9]{4}(-[0-9]{2})?")) return null;
        if (parent.has("effectivePeriod") || parent.has("effectiveTiming")) throw invalid();
        try {
            // Preserve the local collection date even across the international date line.
            LocalDate day = stamp.length() == 10 ? LocalDate.parse(stamp) : OffsetDateTime.parse(stamp).toLocalDate();
            if (day.getYear() < 1900 || day.getYear() > LocalDate.now().getYear() + 1) throw invalid();
            return day;
        } catch (DateTimeException bad) {
            throw invalid();
        }
    }
}
