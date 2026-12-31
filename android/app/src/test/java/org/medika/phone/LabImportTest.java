package com.medika.phone;

import java.io.ByteArrayInputStream;
import java.io.FileInputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.Collections;
import java.util.List;

import org.junit.BeforeClass;
import org.junit.Test;

import static org.junit.Assert.*;

public class LabImportTest {
    static final String FIRST = """
            {"resourceType":"Observation","id":"lab1","status":"final",
             "subject":{"reference":"Patient/p1"},
             "category":[{"coding":[{"system":"http://terminology.hl7.org/CodeSystem/observation-category","code":"laboratory"}]}],
             "code":{"text":"Ferritin","coding":[{"system":"http://loinc.org","code":"2276-4"}]},
             "effectiveDateTime":"2025-07-19T23:15:00-08:00",
             "valueQuantity":{"value":11.50,"unit":"ng/mL"},
             "note":[{"text":"Private comment"}],
             "performer":[{"display":"Private Clinic"}],
             "referenceRange":[{"low":{"value":15},"high":{"value":150}}],
             "interpretation":[{"coding":[{"system":"http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation","code":"L"}]}]}
            """;
    static final String SECOND = FIRST.replace("lab1", "lab2").replace("2025-07-19", "2026-03-10").replace("11.50", "24");
    static final String THIRD = FIRST.replace("lab1", "lab3").replace("2025-07-19", "2026-08-06")
            .replace("11.50", "38").replace("\"L\"", "\"N\"");
    static final String PATIENT = """
            {"resourceType":"Patient","id":"p1","name":[{"text":"Private Name"}]}
            """;
    static Library library;

    static String bundle(String... resources) {
        StringBuilder body = new StringBuilder();
        for (String item : resources) {
            if (!body.isEmpty()) body.append(',');
            body.append("{\"resource\":").append(item).append("}");
        }
        return "{\"resourceType\":\"Bundle\",\"type\":\"collection\",\"entry\":[" + body + "]}";
    }

    @BeforeClass public static void load() throws Exception {
        InputStream input = System.getProperty("medika.glossary") == null
                ? LabImportTest.class.getResourceAsStream("/LabGlossary.json")
                : new FileInputStream(System.getProperty("medika.glossary"));
        library = new Library(input);
    }

    static Results read(String data) throws Exception {
        return LabImport.file(data, library);
    }

    private static Reading single(String data) throws Exception {
        return read(data).readings.get(0);
    }

    private static void rejected(String data) {
        Document.Problem e = assertThrows(Document.Problem.class, () -> read(data));
        assertFalse(e.getMessage().contains("Private"));
        assertFalse(e.getMessage().contains("p1"));
    }

    @Test public void offlineGlossaryAndPreciseSearch() {
        assertTrue(library.tests.size() >= 107);
        assertTrue(library.tests.stream().filter(t -> t.guide != null).count() >= 22);
        Library.Test iron = library.find("Ferritin", "");
        assertTrue(iron.matches("ferrit"));
        assertTrue(iron.matches("2276-4"));
        assertTrue(iron.guide.url.startsWith("https://"));
        assertSame(iron, library.find("Other name", "2276-4"));
        assertNull(library.find("Hemoglobin", "2276-4"));
        assertNull(library.find("Ferritin", "99999-9"));
    }

    @Test public void preservesReportedValueAndCalendarDate() throws Exception {
        Reading first = single(FIRST);
        assertEquals("11.50 ng/mL", first.result());
        assertEquals("15–150", first.range);
        assertEquals("Low", first.flagLabel());
        assertEquals(LocalDate.of(2025, 7, 19), first.date);
        assertTrue(first.flagged());
        assertFalse(first.critical());
        assertTrue(single(FIRST.replace("\"L\"", "\"LL\"")).critical());
        assertNull(single(FIRST.replace("effectiveDateTime", "issued")).date);
        assertNull(single(FIRST.replace("2025-07-19T23:15:00-08:00", "2025-07")).date);
        rejected(FIRST.replace("07-19", "02-30"));
        rejected(FIRST.replace("-08:00", ""));
    }

    @Test public void plotsOnlyComparableFinalSeries() throws Exception {
        Results report = read(bundle(SECOND, PATIENT, THIRD, FIRST));
        Reading.Series series = report.series.get(0);
        assertEquals(3, series.plot.size());
        assertEquals("38", series.latest.value);
        assertEquals("14 ng/mL higher than Mar 10, 2026", series.change(0));
        assertEquals(2, series.flagged);
        assertEquals(2, read(bundle(FIRST, SECOND.replace("ng/mL", "ng/dL"))).series.size());
        for (String changed : List.of(
                SECOND.replace("final", "corrected"), SECOND.replace("final", "unknown"),
                SECOND.replace("2026-03-10", "2025-07-19"), SECOND.replace("effectiveDateTime", "issued"),
                SECOND.replace("\"value\":24", "\"value\":24,\"comparator\":\"<\""))) {
            Reading.Series conflict = read(bundle(FIRST, changed)).series.get(0);
            assertTrue(conflict.plot.isEmpty());
            assertEquals("", conflict.change(0));
        }
    }

    @Test public void limitsAndTextAreNotChartPoints() throws Exception {
        for (String sign : List.of("<", ">", "<=", ">=")) {
            Reading r = single(SECOND.replace("\"value\":24", "\"value\":24,\"comparator\":\"" + sign + "\""));
            assertEquals(sign + "24", r.value);
            assertNull(r.number);
        }
        Reading text = single(FIRST.replace("\"valueQuantity\":{\"value\":11.50,\"unit\":\"ng/mL\"}",
                "\"valueCodeableConcept\":{\"text\":\"Not detected\"}"));
        assertEquals("Not detected", text.value);
        assertNull(text.number);
        rejected(FIRST.replace("11.50", "\"11.50\""));
        rejected(FIRST.replace("11.50", "1e999999"));
        rejected(FIRST.replace("11.50", "null"));
        rejected(FIRST.replace("11.50", "11.50,\"comparator\":\"~\""));
        rejected(FIRST.replace("11.50", "11.50,\"comparator\":\"=\""));
        rejected(FIRST.replace("\"note\":", "\"valueString\":\"other\",\"note\":"));
    }

    @Test public void cannotMixPatientsEvenOnASkippedObservation() {
        rejected(bundle(FIRST, SECOND.replace("p1", "p2")));
        rejected(bundle(SECOND.replace("p1", "p2").replace("final", "cancelled"), FIRST));
        rejected(bundle(PATIENT, FIRST.replace("p1", "p2")));
        rejected(bundle(PATIENT, FIRST, PATIENT));
        rejected(bundle(PATIENT.replace("\"id\"", "\"active\":false,\"id\""), FIRST));
        rejected(bundle(FIRST, FIRST));
        rejected(FIRST.replace("Patient/p1", "#p1"));
        rejected(FIRST.replace("Patient/p1", "Group/p1"));
        rejected(FIRST.replace("Patient/p1", "https://lab.test/Patient/p1/_history/2"));
        rejected(FIRST.replace("Patient/p1", ""));
        rejected(FIRST.replace("Patient/p1", "Patient/p1\",\"identifier\":{\"value\":\"p2\"},\"x\":\""));
        rejected(FIRST.replace("Patient/p1", "Patient/p1\",\"reference\":\"Patient/p2"));
        rejected(FIRST.replace("Patient/p1", "Patient/p1\",\"type\":\"Device"));
    }

    @Test public void resolvesExactFullUrlOnly() throws Exception {
        String urn = "urn:uuid:4c8a6c69-d886-4714-927e-1c11521e86f6";
        String data = bundle(PATIENT, FIRST.replace("Patient/p1", urn))
                .replaceFirst("\"resource\":", "\"fullUrl\":\"" + urn + "\",\"resource\":");
        assertEquals("11.50", single(data).value);
        rejected(data.replaceFirst("4c8a", "0baa"));
        String absolute = data.replace(urn, "https://one.test/base/Patient/p1");
        assertEquals("Ferritin", single(absolute).title);
        rejected(absolute.replaceFirst("one.test", "two.test"));
    }

    private static String entry(String url, String resource) {
        return "{\"fullUrl\":\"" + url + "\",\"resource\":" + resource + "}";
    }

    @Test public void relativeIdsHaveAProviderAndTenant() throws Exception {
        String one = "https://one.test/clinic/r4/";
        String data = "{\"resourceType\":\"Bundle\",\"type\":\"collection\",\"entry\":[" +
                entry(one + "Patient/p1", PATIENT) + "," + entry(one + "Observation/lab1", FIRST) + "," +
                entry(one + "Observation/lab2", SECOND) + "]}";
        assertEquals(2, read(data).readings.size());
        rejected(data.replace(one + "Observation/lab2", "https://two.test/clinic/r4/Observation/lab2"));
        rejected(data.replace(one + "Observation/lab1", one + "other/Observation/lab1"));
        rejected(data.replace(one + "Patient/p1", "https://two.test/clinic/r4/Patient/p1"));
        rejected(data.replace("Observation/lab2", "Observation/lab1"));
        rejected(data.replace(one + "Observation/lab1", "urn:uuid:4c8a6c69-d886-4714-927e-1c11521e86f6"));
        rejected(data.replace("Observation/lab2", "Observation/lab3"));
    }

    @Test public void countsExcludedObservationsAndKeepsNoIncorrectRanges() throws Exception {
        Results report = read(bundle(FIRST.replace("final", "preliminary"), SECOND.replace("final", "entered-in-error"), THIRD));
        assertEquals(2, report.skipped);
        assertEquals(1, report.readings.size());
        rejected(FIRST.replace("laboratory", "vital-signs"));
        rejected(FIRST.replace("2276-4", "718-7"));
        rejected(FIRST.replace("\"note\":", "\"modifierExtension\":[{}],\"note\":"));
        rejected(FIRST.replace("Ferritin", "Private\u202e"));
        rejected(FIRST.replace("Ferritin", "X".repeat(91)));
        assertTrue(single(FIRST.replace("\"low\":", "\"appliesTo\":[{}],\"low\":")).range.isEmpty());
        assertTrue(single(FIRST.replace("\"value\":15", "\"unit\":\"g/dL\",\"value\":15")).range.isEmpty());
        assertTrue(single(FIRST.replace("\"L\"", "\"POS\"")).flagLabel().isEmpty());
        rejected(FIRST.replace("\"L\"", "\"H\"},{\"system\":\"http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation\",\"code\":\"L\""));
    }

    @Test public void panelUsesItsComponentUnitAndReferenceOnly() throws Exception {
        String panel = FIRST.replace("\"valueQuantity\":{\"value\":11.50,\"unit\":\"ng/mL\"}",
                "\"component\":[{\"code\":{\"text\":\"Hemoglobin\"},\"valueQuantity\":{\"value\":12.5,\"unit\":\"g/dL\"}}]");
        Reading r = single(panel);
        assertEquals("Hemoglobin", r.title);
        assertEquals("12.5 g/dL", r.result());
        assertEquals("", r.range);
        assertEquals("", r.flag);
        assertEquals(LocalDate.of(2025, 7, 19), r.date);
    }

    @Test public void malformedDocumentsFailClosed() {
        rejected(FIRST + "{}");
        rejected(FIRST.replace("11.50", "NaN"));
        rejected(FIRST.replace("11.50", "11,\"value\":22"));
        rejected(bundle(FIRST).replace("\"entry\":", "\"link\":[{\"relation\":\"next\"}],\"entry\":"));
        rejected("[".repeat(40) + "0" + "]".repeat(40));
        rejected("x".repeat(Document.MAX_BYTES + 1));
        rejected(bundle(Collections.nCopies(1001, FIRST).toArray(new String[0])));
        assertThrows(java.io.IOException.class, () -> Document.read(new ByteArrayInputStream(new byte[Document.MAX_BYTES + 1])));
        assertThrows(java.io.IOException.class, () -> Document.read(new ByteArrayInputStream(new byte[]{(byte) 0x80})));
    }

    @Test public void validatesAllPages() throws Exception {
        LabImport data = new LabImport(library);
        data.health(FIRST);
        data.page("new", 1);
        data.health(SECOND);
        data.page(null, 0);
        assertEquals(2, data.finish("Test source").readings.size());
        assertThrows(Document.Problem.class, () -> data.page("new", 1));
        assertThrows(Document.Problem.class, () -> data.page(null, 1));
        assertThrows(Document.Problem.class, () -> data.page("large", 1000));
        assertThrows(Document.Problem.class, () -> data.health(THIRD.replace("p1", "p3")));
    }
}
