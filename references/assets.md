# Assets: images, GIFs, video, audio, documents, fonts and music

Last updated: 2026-10-29 13:18 EDT

## §1 What a file carries besides its picture

| Carrier | Typical leak | Check | Fix |
|---|---|---|---|
| EXIF / XMP / IPTC (photos, PNG, PDF) | GPS location, author, camera serial, editing history with file paths, software paths | `publify scan` (exiftool) | `publify strip-meta <file>` (keeps orientation and colour profile) |
| QuickTime / MP4 atoms | recording location, device model, creation tool | same | strip-meta (ffmpeg remux, `-map_metadata -1`) |
| ID3 (audio) | artist, comments | same | strip-meta |
| Office/iWork zips | creator, last modified by, company; body text | scan reads `docProps` and the XML bodies | re-export clean, or edit the properties |
| PDF | author, producer path; text | exiftool + pdftotext | strip-meta (exiftool + qpdf linearize, so the old metadata is not left in an incremental update) |
| SVG | `inkscape:export-filename`, `sodipodi:docname` absolute paths | scanned as text | delete the attributes |
| embedded strings in any binary | a home path or a name | scan (strings) | regenerate the asset |

## §2 What a picture shows

Screenshots and recordings show what was on screen: window titles, other apps, notifications, the menu bar clock, account
names, file paths, tab titles. The scan runs OCR (tesseract) on images and on frames sampled at 10%, 50% and 90% of each
GIF and video, and refuses private names and paths it can read. **OCR misses things: open and look at every image and a
few frames of every animation before publishing.** Fix by re-shooting, cropping, or blurring; stripping metadata does not
change pixels.

Good practice for app footage: record only the app window (not the screen), use synthetic data, crop away window
controls, and keep the source footage outside the repository (excluded folders).

## §3 Generated graphics

Graphics made by scripts (SVG heroes, diagrams) carry no camera metadata, but the **generator scripts** often contain
paths and notes. Keep generators outside the repo unless they are part of the project, and validate the output (`xmllint
--noout` for SVG).

## §4 Licences

- Fonts: ship only fonts whose licence allows redistribution (OFL and similar); system fonts are often licensed for mock-ups only.
- Music and sound: verify the licence of every track before a public video. When unverified, publish a version without
  it and keep the other internal.
- Third-party images and diagrams: credit or replace; a reference picture used while building is not licensed for publishing.
- Data and models: record each one's licence (for example ODC-BY, CC BY-SA, Apache-2.0) in an ATTRIBUTION or Credits section.
