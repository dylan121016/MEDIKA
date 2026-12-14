# Dependencies

Direct dependencies and selected bundled components. See [uv.lock](../server/uv.lock) and [pnpm-lock.yaml](../web/pnpm-lock.yaml) for exact package versions. The iPhone client links Apple platform frameworks including HealthKit, VisionKit, Network, Security, CryptoKit and Swift Charts. [XcodeGen](https://github.com/yonaskolb/XcodeGen) is a development tool used to refresh the checked-in project. The [Android dependency list](../android/dependencies.gradle) pins app and test libraries separately. [Gradle](https://gradle.org/) runs the build and [Robolectric](https://robolectric.org/) exercises Android framework code in tests.

| Package | Used by | Licence | Why |
|---|---|---|---|
| [Gson](https://github.com/google/gson) 2.15.0 | Android | Apache-2.0 | Bounded JSON input for the Android lab reader and offline guide. |
| [Zip4j](https://github.com/srikanth-lingala/zip4j) 2.12.0 | Android | Apache-2.0 | Password-encrypted AES-256 ZIP containing selected rows. |
| [simplejson](https://simplejson.readthedocs.io/) 4.3.0 | selected reports | MIT OR AFL-2.1 | Preserves the original decimal scale of [FHIR JSON quantities](https://hl7.org/fhir/R4/json.html) when the source value is available. |
| `sqlcipher3-wheels` 0.5.7 (bundles SQLCipher 4.12.0 community, SQLite 3.51.1) | vault | zlib/libpng (wrapper); SQLCipher community is BSD-style | Encrypted database with FTS5 and `contentless_delete`. |
| `cryptography` 51.0.1 | vault | Apache-2.0 OR BSD-3-Clause | AES-256-GCM for stored originals and backups, HKDF, scrypt. |
| Fraunces variable font (woff2 from `@fontsource-variable/fraunces` 5.3.1, committed in `macos/Resources/Fonts/` with `OFL.txt`) | shell | SIL OFL 1.1 | The Mac and iPhone apps use the same display face as the web interface. |
| `openmed` 4.0.0 (optional, `specialists` extra) | specialists | Apache-2.0 | MLX model classes for the OpenMed tagger and privacy filter (`openmed.mlx.models.load_model`). Pulls `faker` (MIT), `jieba` (MIT), `jsonschema` (MIT), `pysbd` (MIT), `pyyaml` (MIT), `referencing`/`rpds-py`/`attrs` (MIT). |
| `mlx` 0.32.5 + `mlx-metal` (optional, `specialists`) | specialists | MIT | Runs the add-on models on the Apple GPU. |
| `tokenizers` 0.23.3 (optional, `specialists`) | specialists | Apache-2.0 | Reads each model's `tokenizer.json`. Pulls `huggingface-hub` (Apache-2.0), `hf-xet` (Apache-2.0), `tqdm` (MPL-2.0 AND MIT), `fsspec` (BSD-3-Clause), `filelock` (MIT); Haven never calls the Hub through them. |
| RxNorm Current Prescribable Content 2026-12-07 (data, `specialists/data/rxnorm_names.tsv`) | specialists | Public domain, no licence required (U.S. NLM) | Medicine name → ingredient and RxCUI. Attribution line kept in the file header and docs/specialists.md. |
| CDC CVX codes (19 entries in `specialists/medicines.py`) | specialists | Public domain (CDC) | Vaccine names → CVX codes. |
| `cffi` 2.1.1, `pycparser` 3.12 (pulled in by `cryptography`) | vault | MIT-0; BSD-3-Clause | C bindings used by `cryptography`. |
| OpenSSL 3.6.0 (statically inside the `sqlcipher3-wheels` binary; `PRAGMA cipher_provider` = openssl) | vault | Apache-2.0 | SQLCipher's crypto provider. |
| llama.cpp `llama-server`, release `b12977` (`llama-b12977-bin-macos-arm64.tar.gz`, sha256 pinned in `install.sh`), or Homebrew's `llama.cpp` when its build is ≥ 12977 | runtime | MIT | Runs every model (one loopback process per model). Not a Python package: the installer downloads the official release into `HAVEN_HOME/runtime/`. |
| `uv` 0.13.13 (installed into `HAVEN_HOME/tools/` only when none is on PATH) | runtime (installer) | MIT OR Apache-2.0 | Brings its own Python, so the install needs nothing preinstalled; builds `HAVEN_HOME/venv` from `uv.lock`. |
| CPython 3.12 (python-build-standalone, fetched by uv into `HAVEN_HOME/runtime/python/`) | runtime (installer) | PSF-2.0 (CPython); build scripts BSD-3-Clause | The server's interpreter. |
| `httpx` (already a core dependency) | runtime | BSD-3-Clause | Talks to `llama-server` (streaming) and downloads models (ranged requests). No new Python packages were added by runtime. |
| `vitest` 5.1.2 (dev only) | web | MIT | Unit tests for the SSE reader, markdown and chips, and range-bar maths (`pnpm test`). Not in the built interface. |
| `playwright` 1.65.2 (dev only) | web | Apache-2.0 | Scripted screenshots (`web/scripts/screens.mjs`) and accessibility runs. Not in the built interface; uses an already-cached Chromium, nothing installed globally. |
| `axe-core` 4.14.1 (dev only) | web | MPL-2.0 | Accessibility check of every screen in light and dark (`web/scripts/a11y.mjs`). Not in the built interface. |
| `happy-dom` 21.0.4 (dev only) | web | MIT | A browser-like page for the component test that opening the app starts no download (`src/app/__tests__/frame.test.tsx`). Not in the built interface. |
| `@fontsource-variable/fraunces`, `@fontsource-variable/inter` (from foundation) | web | SIL OFL 1.1 | Typefaces bundled locally into `webdist/assets` (no remote fonts). |
| React 19, React DOM 19 (from foundation) | web | MIT | The interface. No other runtime dependencies: charts, markdown, routing and icons are written in `web/src`. |
| `pypdf` 7.3.0 (`importers` extra) | importers | BSD-3-Clause | PDF text layer in layout mode (keeps lab table columns apart), password check and decryption; also used by `fixtures/build.py` to make the protected fixture. AES needs `cryptography` (already a vault dependency). |
| `pypdfium2` 5.15.2 (`importers`) | importers | Apache-2.0 OR BSD-3-Clause; bundled PDFium BSD-3-Clause / Apache-2.0 | Page previews and rendering scanned pages for OCR (opens every encryption type). |
| `pillow` 13.0.0 (`importers`) | importers | MIT-CMU | Photos: EXIF orientation, previews, page flattening, ECG strip drawing. HEIC is converted with macOS `sips`, not `pillow-heif` (its wheels bundle x265, which is GPL). |
| `numpy` 2.5.5 (`importers`) | importers | BSD-3-Clause (plus 0BSD, MIT, Zlib, CC0 for vendored parts) | DICOM pixel windowing. |
| `pydicom` 3.0.2 (`importers`) | importers | MIT | Reads DICOM headers and pixels. |
| `python-gdcm` 3.2.6 (`importers`) | importers | Apache-2.0 (GDCM itself BSD-3-Clause) | Pixel decoders for JPEG lossless, JPEG-LS and JPEG 2000 DICOM. `pylibjpeg-libjpeg` was not used (GPL-3.0). |
| `pyobjc-framework-vision` 13.1 (`importers`; pulls `pyobjc-core`, `pyobjc-framework-cocoa`, `-quartz`, `-coreml`) | importers | MIT | macOS Vision for on-device OCR and page detection in photos. |
| `reportlab` 5.1.3 (`fixtures` extra, test data and sample PDF when available) | importers (fixtures) | BSD-3-Clause | Generates the synthetic lab-report and discharge-summary PDFs in `fixtures/build.py`. Pulls `charset-normalizer` (MIT). |
| Public sample files in `fixtures/public/` (Synthea FHIR and C-CDA, HL7 C-CDA examples, HL7 FHIR DSTU2 examples, a CC0 chest X-ray) | importers (tests only) | CC0 or public domain; see `fixtures/README.md` and `fixtures/public/SOURCES.json` | Real-world-shaped test inputs. Never shipped in the app. pydicom's sample images are read from the installed package at test time, not copied. |
| `pyzipper` 0.4.0 (core) | importers | MIT | Opens password-protected zips (AES, as MyChart and kp.org make them, and ZipCrypto) once the person types the password. Pulls `pycryptodomex` 3.24.2 (BSD-2-Clause, parts public domain). |
| openFDA drug labels (506, fetched at install by `haven medicines build`; list in `specialists/data/medicine_labels.tsv`) | specialists | Public domain, CC0 1.0 (https://open.fda.gov/license/) | Offline medicine reference: "what the label says" and label passages naming another medicine or its class. Credit line "Source: FDA drug labels via openFDA" shown with every answer. |
| Demo scans in `server/haven/db/demo_assets/` (demo seed only; fetched 2026-12-08, provenance table in that folder's README) | vault | CC0-1.0 and public domain | Rosa's head CT (4 slices, Uppsala University Hospital, CC0) and chest X-ray (M. Häggström, CC0); Daniel's liver ultrasound (M. Häggström, CC0); Elena's knee X-ray (M. Häggström, CC0); Lucy's ankle X-ray (UC San Diego Health via bonepit.com, public domain as US medical imaging). |
