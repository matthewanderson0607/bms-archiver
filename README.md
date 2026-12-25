# bms-archiver

A static website where anyone can search and download BMS songs, without signing in. It is
unofficial, and all rights to the songs belong to their authors.

Downloads use the original file link when there is one. Copies on Google Drive are private,
and only offered for songs whose authors allow redistribution.

The list in `data/library.json` currently has one song, Luminaria by Lime. Scans add
the rest.

## What you need

A Linux machine with Python 3.11 or newer, a torrent client, and enough disk space. Each
BOFU2016 to BOFXVI package is 14 to 24 GiB, and its extracted songs need at least that much
again. Process one event at a time if space is short.

```sh
sudo apt install git python3 unar p7zip-full rclone
git clone https://github.com/matthewanderson0607/bms-archiver.git
cd bms-archiver
python3 -m unittest discover -s tools/tests
```

## 1. Download the event packages

| Events | Source | Format |
| --- | --- | --- |
| BOFU2016 to BOFXVI | <https://blog.polyohm.net/articles/misc/2019/05/02/BMS-package/index.html> | One `.7z` per event, by torrent |
| BOFXVII, BOF:ET | <https://package.bms.ms/> | In folders; format not confirmed yet |

Wait until a torrent is complete before scanning it.

Put each event in its own folder inside `packages/`. The folder name is the event name
shown on the website:

```text
packages/
  BOFU2016/
    the-package.7z
  BOFXVII/
    any folders and archives
  BOF:ET/
```

Leave archives as they are; do not rename the parts of a split archive. The scan
finds songs at any folder depth and in archives inside archives. It reads ZIP, 7z, RAR, LZH
and TAR, even with a missing or wrong extension. Other formats are listed for review.
To keep packages on another disk, add `--packages /path/to/packages --work /path/to/work`
to the scan, and the same `--work` to the upload.

## 2. Scan

```sh
python3 tools/scan.py                    # every event
python3 tools/scan.py --event BOFXVII    # one event; the others are kept
```

This extracts songs to `work/`, reads their charts and writes `data/library.json` and
`review.csv`. Your packages are not changed, and programs inside them are never run.
If it stops, run the same command again: finished archives are not extracted twice. An
archive that was interrupted halfway, such as a large `.7z`, starts over.

BPM ranges include BPM changes inside the chart. The number of keys comes from the lanes
that have notes. The difficulty (1 Beginner, 2 Normal, 3 Hyper, 4 Another, 5 Insane) is the
`#DIFFICULTY` of the chart, or `chart_name` in a `.bmson` file.

## 3. Review

Open `review.csv`. Missing or unclear values are left empty in the library, not guessed.

| Code | Meaning |
| --- | --- |
| `missing`, `invalid`, `bpm`, `keys` | A value is absent or cannot be used |
| `encoding`, `check_text` | The text encoding is unclear |
| `conflict` | Charts of one song disagree |
| `unreadable` | The chart file is damaged |
| `notes` | The notes cannot be shown, so the chart gets no page, or some objects were ignored |
| `duplicate_removed` | Identical charts; listed once |
| `possible_duplicate` | Shared charts, or the same title and artist; both kept |
| `archive_error`, `extract_note` | An archive failed or had an odd file name or link |
| `no_charts`, `loose_charts` | No song found, or charts sit directly in the event folder |
| `permission` | A readme sentence about redistribution, for you to judge (see step 4) |
| `unknown_format` | An archive type the scan cannot read |
| `executable` | A program was found; it was not run |
| `source_missing` | A song with links is no longer in the packages |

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
`level`, `difficulty`, `bpmMin` and `bpmMax`.

The website colors a chart by the difficulty written in its name, such as `[ANOTHER]`, then by
`difficulty`. With neither, its level stays gray, so most `missing` `difficulty` rows need no
correction.

To find a song ID by title: `grep -i "title" data/library.json | cut -c1-30`.

## 4. Add links and permissions

These also go in `data/overrides.json`, next to any corrections:

```json
{
  "0123456789abcdef": {
    "direct_url": "https://example.com/song.zip",
    "official_url": "https://example.com/song",
    "mirror_ok": true,
    "permission_note": "Readme: redistribution allowed"
  }
}
```

| Field | Use |
| --- | --- |
| `direct_url` | Original link that downloads the file itself; always preferred |
| `official_url` | Page that presents the song; shown as "Official page" |
| `mirror_ok` | `true` only if the author allows redistribution; makes the Drive copy public |
| `audio_ok` | `true` only if the author allows the music on this website; see step 7 |
| `audio_credit` | Name shown as "Music: …" in the Live view, as the author asks; the artist if absent |
| `chart_view` | `false` hides the chart pages of a song; `takedown.py` sets this |
| `permission_note` | Where the permission comes from; public in the song list |

Read the `permission` rows in `review.csv` before you decide. The scan reports sentences, for
and against, and never sets `mirror_ok` itself. No row means nothing was found, not that
redistribution is allowed. Setting `mirror_ok` to `true` or `false` marks a song as reviewed
and removes its row.

## 5. Connect Google Drive

Run `rclone config` once and create a remote named `gdrive` of type `drive`, signed in with
your Google account. The scope `drive.file` is enough and safest: rclone then only sees files
it created. With that scope it cannot see a `BMS` folder you made yourself, so let the script
create the folder.

The sign-in is stored in `~/.config/rclone/rclone.conf`. Never put that file in this repository.

## 6. Upload

```sh
python3 tools/upload.py --dry-run    # show what would be uploaded and shared
python3 tools/upload.py --limit 3    # try a few first
python3 tools/upload.py              # upload the rest
```

Each song becomes one ZIP in the `BMS` folder. The script checks the upload, then saves its
file ID and size in `data/library.json`. If it stops, for example at Google's daily upload
limit, run it again later to continue. Use `--redo SONG_ID` to upload a song again.

Files are private. Only songs with `"mirror_ok": true` are shared, file by file, as "Anyone
with the link, Viewer". Keep the `BMS` folder private: the script stops if it is public.

After changing `mirror_ok`, run the upload again before publishing the list.
`python3 tools/upload.py --limit 0` updates sharing without uploading anything.

Do not use `rclone link --unlink` to stop sharing. On Google Drive it does the opposite.

## 7. Add music to the Live view

```sh
sudo apt install ffmpeg python3-numpy
python3 tools/render_audio.py
```

This mixes the sounds of each song with `"audio_ok": true` into `data/audio/SONG_ID.mp3`, about
1.2 MB per minute. Only set `audio_ok` when the author allows the music on a website like this
one, and write where that is said in `permission_note`. Songs are skipped when done before; use
`--redo` to mix them again. A chart gets the music only if at least 90% of its sounds are the
same, at the same time. `.bmson` songs are not supported yet.

The music stays on this computer: Git ignores new files in `data/audio/`, and the home server in
step 10 makes them public. Luminaria is the one exception in Git, from before this rule. On the
copy of the website on GitHub Pages, the Live view of the other songs plays without music.

## 8. Remove a song on request

```sh
python3 tools/takedown.py SONG_ID --note "Removed at the author's request"
```

This removes the Download button, both the original link and the Drive copy, deletes the notes
and music used by the chart pages (in `data/charts/` and `data/audio/`), and stops sharing the file. Later scans and uploads keep the decision. The private copy stays on Drive, and an
"Official page" link stays. If the command reports a failure, the file may still be public:
run it again. Then commit and push the `data` folder, or the website will not change.

## 9. Check the website

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

Open <http://localhost:8000>. This simple server cannot jump to another place in the music, but
GitHub Pages can. Then commit `data/library.json` and `data/charts/` (and
`data/overrides.json` if you made one). This publishes the song details, links, permission notes,
Drive file IDs, and the notes of every chart.

## 10. Run the website at home

The website and its music are served from this computer. BMS files stay on Google Drive.

```sh
sudo apt install caddy
sudo systemctl disable --now caddy    # the default service of the package is not used
caddy run --config Caddyfile
```

Open <http://localhost:8080>. `Caddyfile` only serves the files of the website, never the
packages, scripts or Git folder, and only to this computer. It must run in the repository folder.
New songs and music appear at once, without a commit.

To start it with the computer, save this as `~/.config/systemd/user/bms-archiver.service`, with
the path of your repository:

```ini
[Service]
WorkingDirectory=%h/bms-archiver
ExecStart=/usr/bin/caddy run --config Caddyfile
Restart=always

[Install]
WantedBy=default.target
```

```sh
systemctl --user enable --now bms-archiver
sudo loginctl enable-linger "$USER"    # keep it running without signing in
```

A tunnel then makes it public over HTTPS. Do not open a port on the router: that shows your home
address. Choose one:

- **Tailscale Funnel**: no domain needed; the address ends in `.ts.net`. Its speed is limited.
  Install Tailscale, then run `tailscale funnel --bg 8080`.
  See <https://tailscale.com/kb/1223/funnel>.
- **Cloudflare Tunnel**: needs a domain on Cloudflare. Point the tunnel to
  `http://localhost:8080`. Its terms restrict serving a disproportionate amount of large files,
  so check them before adding a lot of music.
  See <https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/>.

The website is offline whenever this computer or its network is. The copy on GitHub Pages at
<https://matthewanderson0607.github.io/bms-archiver/> updates from `main` after each push.
