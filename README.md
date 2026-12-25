# bms-archiver

A static website to search a personal BMS archive. Song files stay private in Google
Drive; the website only holds the song list and links.

The list in `data/library.json` is currently **sample data**. The first scan replaces it.

## What you need

A Linux machine with Python 3.11 or newer, and space for the packages plus their extracted
contents. Process one event at a time if space is short.

```sh
sudo apt install git python3 unar p7zip-full rclone
git clone https://github.com/matthewanderson0607/bms-archiver.git
cd bms-archiver
python3 -m unittest discover -s tools/tests
```

## 1. Download the event packages

| Events | Source |
| --- | --- |
| BOFU2016 to BOFXVI | <https://blog.polyohm.net/articles/misc/2019/05/02/BMS-package/index.html> |
| BOFXVII, BOF:ET | <https://package.bms.ms/> |

Put each event in its own folder inside `packages/`. The folder name is the event name
shown on the website:

```text
packages/
  BOFU2016/
  BOFXVI/
  BOFXVII/
  BOF:ET/
```

Leave archives as they are; do not rename the parts of a split archive. The scan reads
ZIP, 7z, RAR and LZH, archives inside archives, and folders that are already extracted.
To keep packages on another disk, add `--packages /path/to/packages --work /path/to/work`
to the scan, and the same `--work` to the upload.

## 2. Scan

```sh
python3 tools/scan.py                    # every event
python3 tools/scan.py --event BOFXVII    # one event; the others are kept
```

This extracts songs to `work/`, reads their charts and writes `data/library.json` and
`review.csv`. Your packages are not changed, and programs inside them are never run.
If it stops, run the same command again: finished archives are not extracted twice.

BPM ranges include BPM changes inside the chart. The number of keys comes from the lanes
that have notes.

## 3. Review

Open `review.csv`. Missing or unclear values are left empty in the library, not guessed.

| Code | Meaning |
| --- | --- |
| `missing`, `invalid`, `bpm`, `keys` | A value is absent or cannot be used |
| `encoding`, `check_text` | The text encoding is unclear |
| `conflict` | Charts of one song disagree |
| `unreadable` | The chart file is damaged |
| `duplicate_removed` | Identical charts; listed once |
| `possible_duplicate` | Shared charts, or the same title and artist; both kept |
| `archive_error`, `extract_note` | An archive failed or had an odd file name or link |
| `no_charts`, `loose_charts` | No song found, or charts sit directly in the event folder |
| `executable` | A program was found; it was not run |
| `source_missing` | An uploaded song is no longer in the packages |

To correct a value, create `data/overrides.json` using the song ID from the review file,
then scan again:

```json
{
  "0123456789abcdef": {
    "title": "Correct title",
    "genre": "Correct genre",
    "charts": { "another.bms": { "level": 12, "bpmMin": 90, "bpmMax": 180 } }
  }
}
```

Song fields are `title`, `subtitle`, `artist` and `genre`. Chart fields also include `keys`,
`level`, `bpmMin` and `bpmMax`.

## 4. Connect Google Drive

Run `rclone config` once and create a remote named `gdrive` of type `drive`. The scope
`drive.file` is enough and safest: rclone then only sees files it created. With that scope it
cannot see a `BMS` folder you made yourself, so let the script create the folder.

The sign-in is stored in `~/.config/rclone/rclone.conf`. Never put that file in this repository.

## 5. Upload

```sh
python3 tools/upload.py --dry-run    # list the songs
python3 tools/upload.py --limit 3    # try a few first
python3 tools/upload.py              # upload the rest
```

Each song becomes one ZIP in the `BMS` folder. The script checks the upload, then saves its
file ID and size in `data/library.json`. If it stops, for example at Google's daily upload
limit, run it again later to continue. Use `--redo SONG_ID` to upload a song again.

The script never creates share links. New files do inherit the sharing of their folder, so
keep the `BMS` folder private. Download buttons then only work in a browser signed in to a
Google account that can open the files.

When everything is uploaded, you can delete `work/extracted/` to free space. A later scan
would extract the packages again.

## 6. Check the website

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

Open <http://localhost:8000>, then commit `data/library.json` (and `data/overrides.json` if
you made one). This publishes song details and Drive file IDs, but not the files.

GitHub Pages is not enabled yet. When you want it, choose **Settings > Pages > Deploy from a
branch**, then `main` and `/ (root)`.
