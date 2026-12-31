package com.medika.phone;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.google.gson.Strictness;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.StringReader;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

/** Bounded UTF-8 and strict JSON. Never let a repeated key silently replace a patient or value. */
final class Document {
    static final int MAX_BYTES = 4 * 1024 * 1024;
    private int remaining = 120_000;

    static final class Problem extends IOException {
        Problem(String safeMessage) { super(safeMessage); }
    }

    static Problem size() {
        return new Problem("There’s too much data to check safely. Choose a smaller lab report.");
    }

    static Problem invalid() {
        return new Problem("This isn’t a supported FHIR lab report. Check the original file and try a different export.");
    }

    static String read(InputStream input) throws IOException {
        if (input == null) throw invalid();
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] block = new byte[8192];
        for (int n; (n = input.read(block)) != -1;) {
            if (n == 0 || Thread.currentThread().isInterrupted()) throw invalid();
            if (output.size() + n > MAX_BYTES) throw size();
            output.write(block, 0, n);
        }
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(output.toByteArray())).toString();
    }

    static JsonObject parse(String data) throws Problem {
        if (data == null || data.length() > MAX_BYTES) throw size();
        try (JsonReader reader = new JsonReader(new StringReader(data))) {
            reader.setStrictness(Strictness.STRICT);
            JsonElement parsed = new Document().element(reader, 0);
            if (reader.peek() != JsonToken.END_DOCUMENT || !parsed.isJsonObject()) throw invalid();
            return parsed.getAsJsonObject();
        } catch (Problem e) {
            throw e;
        } catch (IOException | IllegalArgumentException | IllegalStateException e) {
            // Do not propagate parser messages. They may contain report text.
            throw invalid();
        }
    }

    private JsonElement element(JsonReader in, int depth) throws IOException {
        if (--remaining < 0 || depth > 36) throw size();
        switch (in.peek()) {
            case BEGIN_ARRAY:
                JsonArray list = new JsonArray();
                in.beginArray();
                while (in.hasNext()) list.add(element(in, depth + 1));
                in.endArray();
                return list;
            case BEGIN_OBJECT:
                JsonObject fields = new JsonObject();
                in.beginObject();
                while (in.hasNext()) {
                    String key = in.nextName();
                    if (key.length() > 128 || fields.has(key)) throw invalid();
                    fields.add(key, element(in, depth + 1));
                }
                in.endObject();
                return fields;
            case STRING: return new JsonPrimitive(in.nextString());
            case BOOLEAN: return new JsonPrimitive(in.nextBoolean());
            case NUMBER:
                String input = in.nextString();
                if (input.length() > 64) throw size();
                BigDecimal n = new BigDecimal(input);
                if (n.scale() < -64 || n.scale() > 64) throw size();
                return new JsonPrimitive(n);
            case NULL:
                in.nextNull();
                return JsonNull.INSTANCE;
            default: throw invalid();
        }
    }
}
