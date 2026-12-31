package com.medika.phone;

import net.lingala.zip4j.io.outputstream.ZipOutputStream;
import net.lingala.zip4j.model.ZipParameters;
import net.lingala.zip4j.model.enums.AesKeyStrength;
import net.lingala.zip4j.model.enums.AesVersion;
import net.lingala.zip4j.model.enums.EncryptionMethod;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.text.Normalizer;
import java.util.Arrays;
import java.util.Collection;
import java.util.HashSet;

/** One reviewed selection. Only encrypted bytes may be given to a document provider. */
final class Transfer implements AutoCloseable {
    static final int MAX = 100;
    private static final String ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ";
    private final char[] password;
    private final byte[] archive;
    private boolean closed;

    private Transfer(char[] password, byte[] archive) {
        this.password = password;
        this.archive = archive;
    }

    static Transfer prepare(Results source, Collection<Reading> selected) throws IOException {
        if (source.sample || selected.isEmpty() || selected.size() > MAX ||
                !source.readings.containsAll(selected) || new HashSet<>(selected).size() != selected.size()) {
            throw new Document.Problem("Choose up to 100 results from this report.");
        }
        SecureRandom random = new SecureRandom();
        char[] key = new char[23]; // four groups of five symbols, including the dashes when entered
        for (int i = 0; i < key.length; i++) {
            key[i] = i % 6 == 5 ? '-' : ALPHABET.charAt(random.nextInt(ALPHABET.length()));
        }
        try {
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            ZipParameters entry = new ZipParameters();
            entry.setFileNameInZip("Results.csv");
            entry.setEncryptFiles(true);
            entry.setEncryptionMethod(EncryptionMethod.AES);
            entry.setAesKeyStrength(AesKeyStrength.KEY_STRENGTH_256);
            entry.setAesVersion(AesVersion.TWO);
            try (ZipOutputStream zip = new ZipOutputStream(buffer, key)) {
                zip.putNextEntry(entry);
                row(zip, "Test", "Result", "Unit", "Date", "Reference range", "Flag", "LOINC", "Result status");
                for (Reading r : selected) {
                    row(zip, r.title, r.value, r.unit, r.date == null ? "" : r.date.toString(),
                            r.range, r.flag, r.loinc, r.status);
                }
                zip.closeEntry();
            }
            return new Transfer(key, buffer.toByteArray());
        } catch (IOException | RuntimeException e) {
            Arrays.fill(key, '\0');
            throw e;
        }
    }

    private static void row(ZipOutputStream zip, String... cells) throws IOException {
        StringBuilder text = new StringBuilder();
        for (String cell : cells) {
            if (text.length() != 0) text.append(',');
            String folded = Normalizer.normalize(cell, Normalizer.Form.NFKC).replaceFirst("^[\\p{Z}\\p{C}\\s]+", "");
            if (!folded.isEmpty() && "=+-@".indexOf(folded.charAt(0)) >= 0 &&
                    !cell.matches("[+-]?[0-9]+(?:\\.[0-9]+)?")) {
                // Don't mutate a medical value to escape it. Let the owner choose another row.
                throw new Document.Problem("An entry could run as a spreadsheet formula. Leave it out and check the original.");
            }
            text.append('"').append(cell.replace("\"", "\"\"")).append('"');
        }
        byte[] bytes = text.append("\r\n").toString().getBytes(StandardCharsets.UTF_8);
        try {
            zip.write(bytes);
        } finally {
            Arrays.fill(bytes, (byte) 0);
        }
    }

    synchronized String displayCode() {
        if (closed) throw new IllegalStateException();
        return new String(password);
    }

    synchronized byte[] encryptedCopy() {
        if (closed) throw new IllegalStateException();
        return archive.clone();
    }

    @Override public synchronized void close() {
        closed = true;
        Arrays.fill(password, '\0');
        Arrays.fill(archive, (byte) 0);
    }
}
