package com.medika.phone;

/** A Health Connect data source, retained only while choosing which source to read. */
final class Source {
    final String id, title, publisher;

    Source(String id, String name, String publisher) {
        this.id = id;
        String clean = name.replaceAll("[\\p{C}\\p{Zl}\\p{Zp}]", " ").trim();
        this.title = clean.isEmpty() || clean.length() > 100 ? "Health Connect" : clean;
        this.publisher = publisher;
    }
}
