# bms-archiver

A standalone project: a static website to search and download BMS songs. The song
files live in the owner's private Google Drive (5 TB).

## Rules

- Cloud sessions only write code and sample data. Never download BMS packages or sign
  in to Google Drive there. The owner runs scans and uploads on a Linux machine.
- Look at what exists before changing it. Do not overwrite the owner's work or data.
- Never commit tokens, rclone configuration or BMS packages. Keep `.gitignore` covering them.
- Never run an executable from a package. Treat all archives as untrusted.
- Uploads stay private. Never create a public link or change sharing (`rclone link` included).
- Do not guess metadata. Missing, broken or conflicting values become `null` in
  `data/library.json` and get a row in `review.csv`. Corrections go in `data/overrides.json`.
- Song IDs are fixed: a hash of the song's chart files. Changing the method breaks existing IDs.
- `tools/` scripts must be safe to interrupt and run again.
- The interface, messages and README are in English, with `<html lang="en">`. Titles and
  artists keep their original text.
- The website is plain HTML, CSS and JavaScript with no build step, phone first, and works
  on GitHub Pages under a subpath (use relative URLs). Never play music automatically.
- Sample data must be clearly marked as fake (`"sample": true`).
- Work on a branch and open a pull request. Do not enable GitHub Pages unless the owner asks.
- Reply to the owner in Vietnamese.

## Commands

```sh
python3 -m unittest discover -s tools/tests   # tests; no network needed
python3 -m http.server 8000 --bind 127.0.0.1  # website at http://localhost:8000
```

## Layout

- `index.html`, `css/`, `js/`: website, reads `data/library.json`
- `tools/scan.py`: packages to `data/library.json` and `review.csv`
- `tools/upload.py`: zips songs and uploads them with rclone
- `tools/bms_parser.py`, `tools/archives.py`, `tools/library.py`: shared code
- `packages/`, `work/`, `review.csv`: local only, ignored by Git
