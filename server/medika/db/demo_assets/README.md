# Demo assets (for `medika demo-seed` only)

The pictures behind the Rivera sample family's scans. The family, their dates and every
report are fictional; each picture is a real scan of an unknown person that its author or
the law placed in the public domain (CC0 or public domain only). Each record's report says
so ("Fictional sample report; the picture is a real, public-domain scan of someone else").

All files were fetched on 2026-12-08 from Wikimedia Commons. The licence was read on each
file's own page (quoted below). Every picture was looked at before use: no names, dates,
hospital names or IDs are burned into the pixels, and all metadata (EXIF, JPEG comments) was
removed by re-encoding. The DICOM test fixtures under `fixtures/` are separate test data and
are not used here.

| File (size) | Used for | Source file and page | Author or agency | Licence, as stated on the file page | Changes |
|---|---|---|---|---|---|
| `ct_head.png` (215 KB) | Rosa: CT head after a fall | "Computed tomography of human brain (6).png", "(12).png", "(18).png", "(22).png"; https://commons.wikimedia.org/wiki/File:Computed_tomography_of_human_brain_(12).png (and (6), (18), (22)) | Department of Radiology, Uppsala University Hospital; uploaded by Mikael Häggström | "This file is made available under the Creative Commons CC0 1.0 Universal Public Domain Dedication. The person who associated a work with this deed has dedicated the work to the public domain by waiving all of their rights to the work worldwide under copyright law, including all related and neighboring rights, to the extent allowed by law." (CC0 1.0) | Four 512×512 slices placed in a 2×2 grid (1024×1024), greyscale PNG. |
| `chest_xray.jpg` (65 KB) | Rosa: chest X-ray | "Normal posteroanterior (PA) chest radiograph (X-ray).jpg"; https://commons.wikimedia.org/wiki/File:Normal_posteroanterior_(PA)_chest_radiograph_(X-ray).jpg | Mikael Häggström (own work, 2017-06-28) | Same CC0 1.0 statement as above. | Downscaled to 900 px, greyscale, re-encoded. Keeps the "Dx"/"Sin" side markers (left/right, not identifying). |
| `liver_ultrasound.jpg` (57 KB) | Daniel: liver ultrasound | "Ultrasonography of a normal liver.jpg"; https://commons.wikimedia.org/wiki/File:Ultrasonography_of_a_normal_liver.jpg | Mikael Häggström (own work, 2017-12-20) | Same CC0 1.0 statement as above. | Greyscale, re-encoded (the original's encoder comment removed). 794×585, not resized. |
| `knee_xray.jpg` (51 KB) | Elena: knee X-ray | "X-ray of a normal knee by anteroposterior projection.jpg"; https://commons.wikimedia.org/wiki/File:X-ray_of_a_normal_knee_by_anteroposterior_projection.jpg | Mikael Häggström, M.D. (own work, self-exam, 2018-01-05) | Same CC0 1.0 statement as above. | Cropped 110 px from the left (removes a "Dx" side marker), downscaled to 1200 px long side, greyscale. |
| `ankle_xray_child.jpg` (59 KB) | Lucy: ankle X-ray | "X-ray of the ankle of a 9 year old female - case 1 - anteroposterior.jpg"; https://commons.wikimedia.org/wiki/File:X-ray_of_the_ankle_of_a_9_year_old_female_-_case_1_-_anteroposterior.jpg | Staff at the Department of Radiology, UC San Diego Health (source: bonepit.com) | "This file is in the public domain because it is a work of medical imaging created in the United States and does not contain additional copyrightable graphics. See Meta:Wikilegal/Copyright of Medical Imaging for details." | Cropped 40 px from the right (an edge mark), downscaled to 1200 px long side, greyscale. |

Note on the ankle X-ray: its public-domain status rests on the Commons position that US
medical imaging has no copyright, not on an author's dedication. It meets the rule (the file
page states public domain), but it is the one picture without a CC0 deed; swap it for a CC0
child X-ray if one is found.

The lab report, discharge summary and vaccine card are drawn by `medika/db/demo.py` at seed
time, so their printed dates always match the records (which are dated relative to today).
