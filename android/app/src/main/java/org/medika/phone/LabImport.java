package com.medika.phone;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import java.net.URI;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static com.medika.phone.Document.Problem;
import static com.medika.phone.Document.invalid;
import static com.medika.phone.Document.size;

/** FHIR R4 files and Health Connect pages both pass through this patient boundary. */
final class LabImport {
    static final int MAX_RESOURCES = 1000;
    private static final String ID = "[A-Za-z0-9.\\-]{1,64}";
    private static final String UUID = "urn:uuid:[\\da-fA-F]{8}(?:-[\\da-fA-F]{4}){3}-[\\da-fA-F]{12}";

    private final Library library;
    private final List<Reading> results = new ArrayList<>();
    private final Set<String> ids = new HashSet<>();
    private final Set<String> pageTokens = new HashSet<>();
    private String patient;
    private int skipped, resources, totalSize;

    LabImport(Library library) {
        this.library = library;
    }

    static Results file(String data, Library library) throws Problem {
        JsonObject root = Document.parse(data);
        LabImport importer = new LabImport(library);
        if ("Observation".equals(text(root, "resourceType"))) {
            importer.observe(root, false, "");
        } else {
            if (!"Bundle".equals(text(root, "resourceType")) ||
                    !text(root, "type").matches("collection|document|searchset") ||
                    root.has("modifierExtension")) throw invalid();
            for (JsonElement link : list(root, "link")) {
                if (text(object(link), "relation").matches("next|previous")) {
                    throw new Problem("This file is one page of a longer report. Choose a complete export for one person.");
                }
            }
            JsonArray entries = list(root, "entry");
            if (entries.size() > MAX_RESOURCES) throw size();
            Set<String> fullUrls = new HashSet<>();
            String id = null, url = null;
            for (JsonElement element : entries) {
                JsonObject entry = object(element);
                if (entry.has("modifierExtension")) throw invalid();
                String full = text(entry, "fullUrl");
                if (!full.isEmpty() && !fullUrls.add(full)) throw invalid();
                JsonObject resource = object(entry.get("resource"));
                String type = text(resource, "resourceType");
                if (type.equals("Patient")) {
                    if (id != null || resource.has("modifierExtension") || resource.has("link")
                            || (resource.has("active") && !isTrue(resource.get("active")))) throw mixed();
                    id = text(resource, "id");
                    url = full;
                    if (!id.matches(ID) || (!url.isEmpty() && !validPatientRef(url))) throw mixed();
                    if (!url.isEmpty() && !url.startsWith("urn:uuid:") && !url.endsWith("Patient/" + id)) throw mixed();
                } else if (type.equals("Observation")) {
                    importer.observe(resource, false, full);
                } else {
                    // A Composition or DiagnosticReport can carry a different patient
                    // even if none of its narrative content will be displayed.
                    JsonObject subject = optional(resource, "subject");
                    if (text(subject, "reference").matches("(?:.*/)?Patient/.*|urn:uuid:.*")) {
                        importer.identify(resource, full);
                    }
                }
            }
            if (id != null && importer.patient != null && !importer.patient.equals("Patient/" + id)
                    && !importer.patient.equals(url)) throw mixed();
        }
        return importer.finish("FHIR file");
    }

    private static boolean isTrue(JsonElement element) {
        return element.isJsonPrimitive() && element.getAsJsonPrimitive().isBoolean() && element.getAsBoolean();
    }

    void page(String next, int remaining) throws Problem {
        if (remaining < 0 || remaining > MAX_RESOURCES - resources) throw size();
        if (next == null && remaining != 0 || next != null && (next.isEmpty() || !pageTokens.add(next))) {
            throw new Problem("Health Connect couldn’t return the full report. Try reading it again.");
        }
        if (pageTokens.size() > 50) throw size();
    }

    void health(String data) throws Problem {
        if (data == null || data.length() > 256 * 1024) throw size();
        totalSize += data.length();
        if (totalSize > Document.MAX_BYTES) throw size();
        JsonObject resource = Document.parse(data);
        if (!"Observation".equals(text(resource, "resourceType"))) throw invalid();
        observe(resource, true, "");
    }

    Results finish(String source) throws Problem {
        if (results.isEmpty()) throw new Problem(
                "No supported lab results found. Check the original source for pending, missing or unsupported tests.");
        return new Results(results, skipped, false, source);
    }

    private void identify(JsonObject resource, String full) throws Problem {
        JsonObject subject = optional(resource, "subject");
        String ref = text(subject, "reference");
        if (!validPatientRef(ref) || subject.has("identifier") ||
                subject.has("type") && !"Patient".equals(text(subject, "type"))) throw mixed();
        if (!full.isEmpty() && ref.startsWith("Patient/")) {
            // A relative reference belongs to the containing REST service, including
            // the tenant path. A UUID is not a REST base. Never fetch these URLs.
            String type = text(resource, "resourceType"), id = text(resource, "id");
            int start = full.lastIndexOf("/" + type + "/");
            if (start < 0 || !type.matches("[A-Za-z]+")) throw mixed();
            String last = full.substring(start + type.length() + 2);
            if (!last.matches(ID) || !id.isEmpty() && !last.equals(id)) throw mixed();
            ref = full.substring(0, start + 1) + ref;
            if (!validPatientRef(ref)) throw mixed();
        }
        if (patient != null && !patient.equals(ref)) throw mixed();
        patient = ref;
    }

    private void observe(JsonObject obs, boolean health, String full) throws Problem {
        if (++resources > MAX_RESOURCES) throw size();
        identify(obs, full);
        String id = text(obs, "id");
        if (!id.isEmpty() && (!id.matches(ID) || !ids.add(id))) {
            throw new Problem("The same test record appears more than once. Choose the latest report.");
        }
        String status = text(obs, "status");
        if (!status.matches("final|amended|corrected|unknown") || hasModifier(obs) || obs.has("contained")
                || obs.has("focus") || !health && !isLab(obs)) {
            skipped++;
            return;
        }
        JsonArray parts = list(obs, "component");
        if (parts.size() > 100) throw size();
        if (parts.isEmpty() || hasValue(obs)) add(obs, obs, status);
        for (JsonElement part : parts) add(obs, object(part), status);
    }

    private void add(JsonObject parent, JsonObject value, String status) throws Problem {
        if (results.size() + skipped >= MAX_RESOURCES) throw size();
        Reading row = Observation.read(parent, value, status);
        if (row == null || library.conflicting(row.title, row.loinc)) skipped++;
        else results.add(row);
    }

    private static boolean isLab(JsonObject obs) throws Problem {
        for (JsonElement category : list(obs, "category")) {
            for (JsonElement c : list(object(category), "coding")) {
                JsonObject coding = object(c);
                if ("laboratory".equals(text(coding, "code")) &&
                        "http://terminology.hl7.org/CodeSystem/observation-category".equals(text(coding, "system"))) return true;
            }
        }
        return false;
    }

    private static boolean hasModifier(JsonElement element) {
        if (element.isJsonObject()) {
            for (Map.Entry<String, JsonElement> field : element.getAsJsonObject().entrySet()) {
                if (field.getKey().equals("modifierExtension") || hasModifier(field.getValue())) return true;
            }
        } else if (element.isJsonArray()) {
            for (JsonElement part : element.getAsJsonArray()) if (hasModifier(part)) return true;
        }
        return false;
    }

    private static boolean hasValue(JsonObject obs) {
        for (String key : obs.keySet()) if (key.startsWith("value")) return true;
        return false;
    }

    private static boolean validPatientRef(String ref) {
        if (ref.length() > 512 || ref.contains("..") || ref.endsWith("/.")) return false;
        if (ref.matches("Patient/" + ID) || ref.matches(UUID)) return true;
        try {
            URI uri = URI.create(ref);
            return "https".equals(uri.getScheme()) && uri.getHost() != null && uri.getUserInfo() == null
                    && uri.getQuery() == null && uri.getFragment() == null
                    && uri.getRawPath().matches("/(?:[^/]+/)*Patient/" + ID);
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    private static Problem mixed() {
        return new Problem("These records don’t identify one patient consistently. Choose a report for just one person.");
    }

    static JsonObject object(JsonElement value) throws Problem {
        if (value == null || !value.isJsonObject()) throw invalid();
        return value.getAsJsonObject();
    }

    static JsonObject optional(JsonObject parent, String key) throws Problem {
        return parent.has(key) ? object(parent.get(key)) : new JsonObject();
    }

    static JsonArray list(JsonObject parent, String key) throws Problem {
        if (!parent.has(key)) return new JsonArray();
        if (!parent.get(key).isJsonArray()) throw invalid();
        return parent.getAsJsonArray(key);
    }

    static String text(JsonObject parent, String key) throws Problem {
        if (!parent.has(key)) return "";
        if (!parent.get(key).isJsonPrimitive()) throw invalid();
        JsonPrimitive primitive = parent.getAsJsonPrimitive(key);
        if (!primitive.isString()) throw invalid();
        return primitive.getAsString();
    }
}
