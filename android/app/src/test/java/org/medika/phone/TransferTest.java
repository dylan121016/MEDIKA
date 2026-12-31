package com.medika.phone;

import net.lingala.zip4j.io.inputstream.ZipInputStream;
import net.lingala.zip4j.model.LocalFileHeader;
import net.lingala.zip4j.model.enums.AesKeyStrength;
import net.lingala.zip4j.model.enums.AesVersion;
import net.lingala.zip4j.model.enums.EncryptionMethod;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;

import org.junit.BeforeClass;
import org.junit.Test;

import static com.medika.phone.LabImportTest.*;
import static org.junit.Assert.*;

public class TransferTest {
    @BeforeClass public static void init() throws Exception { load(); }

    static String unzip(byte[] content, String key) throws IOException {
        try (ZipInputStream input = new ZipInputStream(new ByteArrayInputStream(content), key.toCharArray())) {
            LocalFileHeader header = input.getNextEntry();
            assertEquals("Results.csv", header.getFileName());
            assertTrue(header.isEncrypted());
            assertEquals(EncryptionMethod.AES, header.getEncryptionMethod());
            assertEquals(AesVersion.TWO, header.getAesExtraDataRecord().getAesVersion());
            assertEquals(AesKeyStrength.KEY_STRENGTH_256, header.getAesExtraDataRecord().getAesKeyStrength());
            String csv = Document.read(input);
            assertNull(input.getNextEntry());
            return csv;
        }
    }

    @Test public void oneSelectionOneNewCode() throws Exception {
        Results results = read(bundle(PATIENT, FIRST, THIRD));
        List<Reading> chosen = List.of(results.readings.get(1));
        Transfer export = Transfer.prepare(results, chosen);
        try (export; Transfer next = Transfer.prepare(results, chosen)) {
            byte[] data = export.encryptedCopy();
            String key = export.displayCode();
            assertTrue(key.matches("[2-9A-HJ-NP-Z]{5}(-[2-9A-HJ-NP-Z]{5}){3}"));
            assertFalse(Arrays.equals(data, next.encryptedCopy()));
            assertNotEquals(key, next.displayCode());
            assertFalse(new String(data, StandardCharsets.ISO_8859_1).contains("Ferritin"));
            assertThrows(IOException.class, () -> unzip(data, next.displayCode()));
            String csv = unzip(data, key);
            assertTrue(csv.contains("\"Ferritin\",\"11.50\",\"ng/mL\",\"2025-07-19\",\"15–150\",\"L\",\"2276-4\",\"final\""));
            for (String excluded : List.of("Private", "lab1", "Patient", "p1", "2026-08-06", "\"38\"")) {
                assertFalse(csv.contains(excluded));
            }
            data[65] ^= 4;
            assertThrows(IOException.class, () -> unzip(data, key));
        }
        assertThrows(IllegalStateException.class, export::displayCode);
        assertThrows(IllegalStateException.class, export::encryptedCopy);
    }

    @Test public void blocksUnselectedAndSampleResults() throws Exception {
        Results source = read(FIRST), other = read(SECOND);
        Results sample = new Results(source.readings, 0, true, "Example");
        assertThrows(Document.Problem.class, () -> Transfer.prepare(source, List.of()));
        assertThrows(Document.Problem.class, () -> Transfer.prepare(source, other.readings));
        assertThrows(Document.Problem.class, () -> Transfer.prepare(sample, sample.readings));
        assertThrows(Document.Problem.class, () -> Transfer.prepare(source,
                List.of(source.readings.get(0), source.readings.get(0))));
    }

    @Test public void refusesFormulasAndKeepsNegativeValuesAndDelimiters() throws Exception {
        for (String unsafe : List.of("＝cmd()", "+cmd", "-Command()", "@value", "=1+1", "\u00a0=cmd()")) {
            Results results = read(FIRST.replace("Ferritin", unsafe));
            assertThrows(Document.Problem.class, () -> Transfer.prepare(results, results.readings));
        }
        Results negative = read(FIRST.replace("11.50", "-1.25").replace("Ferritin", "Test, \\\"A\\\""));
        try (Transfer file = Transfer.prepare(negative, negative.readings)) {
            assertTrue(unzip(file.encryptedCopy(), file.displayCode()).contains("\"Test, \"\"A\"\"\",\"-1.25\""));
        }
    }

    @Test public void exchangeWithMac() throws Exception {
        String location = System.getProperty("medika.exchange");
        if (location == null) {
            // A normal Android Studio run exercises the same path with a local FHIR fixture.
            Results example = read(bundle(PATIENT, FIRST, SECOND));
            try (Transfer file = Transfer.prepare(example, example.readings)) {
                assertTrue(unzip(file.encryptedCopy(), file.displayCode()).contains("2026-03-10"));
            }
            return;
        }
        Path folder = Path.of(location);
        Results mac = read(Files.readString(folder.resolve("mac.json")));
        assertEquals(3, mac.readings.size());
        assertTrue(mac.readings.stream().allMatch(r -> "unknown".equals(r.status)));
        assertTrue(mac.readings.stream().anyMatch(r -> "<5".equals(r.value) && r.number == null));
        assertTrue(mac.series.stream().allMatch(s -> s.plot.isEmpty()));
        List<Reading> checked = mac.readings.stream().filter(r -> !r.title.equals("Hemoglobin")).toList();
        assertEquals(2, checked.size());
        try (Transfer file = Transfer.prepare(mac, checked)) {
            Files.write(folder.resolve("android.zip"), file.encryptedCopy());
            Files.writeString(folder.resolve("test-code.txt"), file.displayCode());
        }
    }
}
