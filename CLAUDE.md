# bms-archiver

A public static website where anyone can search and download BMS songs without signing
in. Backup copies live in the owner's Google Drive (5 TB) and are private unless the
author allows redistribution.

## Rules

- This project is independent. Never use data, song codes or code from the owner's older
  BMS sheet and app.
- Current scope: website and scripts, with Luminaria and songs that the owner sends. The website
  is public on GitHub Pages from `main`. The owner runs scans and uploads on a Linux machine.
- Claude may download a BMS package only from a Google Drive link that the owner sends in the chat.
  Keep it in a folder that Git ignores, scan it with `--add`, render its music with
  `tools/render_audio.py`, then delete the downloaded copy. Never sign in to the owner's Drive or
  change anything there, and never put such a link on the website.
- Look at what exists before changing it. Do not overwrite the owner's work or data.
- Never commit tokens, rclone configuration or BMS packages. Keep `.gitignore` covering them.
- Never run an executable from a package. Treat all archives as untrusted.
- Uploads are private. Only a file whose song has `mirror_ok: true` may be shared, one file at
  a time, as "Anyone with the link, Viewer". Never share a folder.
- `data/audio/SONG_ID.mp3` is public. `tools/render_audio.py` makes it for every song unless
  `audio_ok: false` is set in `data/overrides.json`. A takedown deletes it and sets
  `audio_ok: false` so scans and renders do not bring it back.
- Only the owner sets `mirror_ok`, in `data/overrides.json`. Scripts never set it to true; the
  scan only reports redistribution statements from readme files in `review.csv`.
- Never use `rclone link`: on Google Drive it ignores `--unlink` and turns sharing on.
- Do not guess metadata. Missing, broken or conflicting values become `null` in
  `data/library.json` and get a row in `review.csv`. Corrections go in `data/overrides.json`.
- Song IDs are fixed: a hash of the song's chart files. Changing the method breaks existing IDs.
- `data/charts/SONG_ID.json` holds the notes, positions as exact fractions grouped by measure
  (format in `tools/bms_notes.py`). A chart that cannot be read without guessing gets no page and
  a `notes` row in `review.csv`. `#RANDOM` always uses branch 1. Only `chart.html` and `play.html` load
  these files. A takedown deletes them and sets `chart_view: false` so that scans do not bring them back.
- `tools/` scripts must be safe to interrupt and run again.
- The interface, messages and README are in English, with `<html lang="en">`. Titles and
  artists keep their original text.
- The website is plain HTML, CSS and JavaScript with no build step, phone first, and works
  on GitHub Pages under a subpath (use relative URLs). Never play music automatically.
- The website has no sample songs. Any sample data must be clearly marked as fake
  (`"sample": true`, IDs starting with `sample-`).
- Work on a branch and open a pull request.
- Reply to the owner in Vietnamese.

## Links

Each song in `data/library.json` has `direct_url`, `official_url`, `drive_file_id`, `size`,
`mirror_ok` (default `false`) and `permission_note`. The website shows:

1. Download with `direct_url`, the original file link, when there is one.
2. Otherwise Download with `https://drive.google.com/uc?export=download&id=FILE_ID`, only if
   `mirror_ok` is `true`. Never link to Drive's file viewer. Large files get the note "Google
   Drive may ask you to confirm before downloading."
3. "Official page" when `official_url` is set. A page that only presents the song goes here.
4. "Not available yet" when there is none of these.

## Design

- Depth comes from tone (page, sheet, control), with large corners and few lines or shadows.
- A song in the list is only its title, artist, event and an arrow. When sorting by level or
  BPM, that value comes before the artist; the level range covers the charts that match.
- The arrow opens the song in place: charts are grouped in a box per key count, headed "7 Keys"
  or "14 Keys", with each level on the right in the color of its difficulty. The last lines are
  Download, "Official page" or "Not available yet". File size and the Google Drive note sit
  inside the Download line.
- Difficulty colors: Beginner blue, Normal green, Hyper yellow, Another red, Insane purple; gray
  when unknown. A difficulty in the chart's name wins over `difficulty` (`#DIFFICULTY`, 1 to 5).
- Sorting by title, level or BPM; tapping the active one reverses it.
- Search pill, a scrolling row of filter chips, and a filter sheet that rises from the bottom.
- Everything else is black and white. Only `chart.html` and `play.html` draw the key lanes.
- `chart.html?id=SONG_ID&chart=N` (N from 1) opens from a chart in the list, with the views
  "Chart" and "Live". The drawing area is dark in both themes and has its own note colors, set
  in `js/notes.js`. Do not use those colors anywhere else but `play.html`.
- "Chart" has one fixed layout and size: 36 beats per column, 26 px per beat, the lane
  sizes in `js/notes.js`, the note sizes in `js/chart.js`. It does not adapt to the screen. Each column is its own canvas.
- "Live" gives the notes as much height as it can. Title and facts are hidden there, and the
  position bar, music credit and buttons sit at the bottom. On a phone, the drawing area of both
  views goes edge to edge.
- From 65rem wide, Live has the notes and an upright wave on the left, and the title, facts, buttons
  and keyboard shortcuts in a column on the right. Chart uses the full width of the window.
- The density bar is a wave: the more notes in a stretch of time, the taller its bar.
- "Live" starts only after Play. Some songs have music, loaded at the first Play. The notes follow
  the clock of the music, and "Music: …" names the author.
- Google Sans (SIL Open Font License) is served from `fonts/`; Japanese and Korean use system
  fonts. Icons are inline, so the site loads nothing from other servers.
- The look is related to the owner's older app, but no code was copied from it.

## Commands

```sh
python3 -m unittest discover -s tools/tests   # tests; no network needed
python3 tools/stamp.py                        # after every change in css/ or js/
python3 -m http.server 8000 --bind 127.0.0.1  # website at http://localhost:8000
```

## Test set

- Test every feature related to charts with the Luminaria package in `work/ref/` as well. Never
  commit the package, its sound files, or images from it.
- The owner chose to publish the song's details, notes and mixed music on the website, as the
  tools write them: its entry in `data/library.json`, `data/charts/f05634dc87d146c2.json` and
  `data/audio/f05634dc87d146c2.mp3`. The author allows free songs, BMS included, to be used
  non-commercially with credit to "Lime / Kankitsu" (<https://kanki2.net/#guidelines>), so the
  website must stay non-commercial and keep that credit. No other data from the package is committed.
- Figures to check against: Hyper 1272 notes, Another 1870 notes, BPM 197 to 227, and
  about 148 seconds of mixed audio.
- Without the package those tests are skipped, not failed.
- `tools/tests/` also has small made-up charts for long notes, `#LNOBJ`, STOP, `#RANDOM`,
  Shift-JIS file names, and 5, 9 and 14 keys.
- `work/ref/` holds the owner's reference files. Never commit anything from it.

## Layout

- `index.html`, `js/app.js`: song list, reads `data/library.json`
- `chart.html`, `js/chart.js`: chart page, reads one `data/charts/SONG_ID.json`
- `play.html`, `js/play.js`, `css/play.css`: test of playing a chart by touch on an upright tablet; not linked
  from the website. Its music is the mixed file, so keys make no sound.
  It is flat like the website: no gradients, glow, shadows or 3D keys
- `android/`: wraps `play.html` and the songs in `data/` in a test app; `android/build.sh` writes the APK to
  `android/build/`, which Git ignores. Never commit the APK or its key
- `js/notes.js`: reads and draws notes, for `chart.html` and `play.html`
- `js/common.js`: shared by all; `about.html`, `css/`, `fonts/`: rest of the website
- `tools/scan.py`: packages to `data/library.json`, `data/charts/` and `review.csv`
- `tools/upload.py`: zips songs, uploads them with rclone and shares the allowed ones
- `tools/render_audio.py`: mixes the music of songs into `data/audio/` (unless `audio_ok: false`)
- `tools/stamp.py`: marks the CSS and JavaScript links in the pages, so browsers load new versions
- `tools/takedown.py`: removes the download, chart pages and music of a song and stops sharing its file
- `tools/drive.py`: rclone and Drive sharing; `tools/permissions.py`: readme search
- `tools/bms_notes.py`: notes and timing of a chart
- `tools/bms_parser.py`, `tools/archives.py`, `tools/library.py`: shared code
- `packages/`, `work/`, `review.csv`: local only, ignored by Git
