"""Shared file handling for the scan and upload scripts."""
import fcntl
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Where a song can be downloaded. The owner sets all of these except the Drive ID and size.
LINK_DEFAULTS = {"direct_url": None, "official_url": None, "drive_file_id": None, "size": None,
                 "mirror_ok": False, "permission_note": None}
OWNER_FIELDS = ("direct_url", "official_url", "mirror_ok", "permission_note")
TEXT_FIELDS = ("title", "subtitle", "artist", "genre")
CHART_PAGE_FIELDS = ("title", "subtitle", "level", "difficulty", "keys", "bpmMin", "bpmMax", "notes")


def add_common_arguments(parser):
    parser.add_argument("--work", type=Path, default=ROOT / "work",
                        help="folder for extracted songs and progress (default: work/)")
    parser.add_argument("--library", type=Path, default=ROOT / "data" / "library.json")
    parser.add_argument("--overrides", type=Path, default=ROOT / "data" / "overrides.json",
                        help="your corrections, links and permissions by song ID")


def load_overrides(path):
    """Load the owner's corrections, refusing anything that looks like a mistake."""
    overrides = json.loads(path.read_text("utf-8")) if path.exists() else {}
    for song_id, fixes in overrides.items():
        for key, value in fixes.items():
            if key == "charts":
                continue
            valid = key in TEXT_FIELDS + OWNER_FIELDS + ("chart_view", "audio_ok", "audio_credit")
            if key in ("mirror_ok", "chart_view", "audio_ok"):
                valid = isinstance(value, bool)
            elif key.endswith("_url"):
                valid = valid and (value is None or re.fullmatch(r"https?://[^\s/]+\S*", str(value)))
            elif valid:
                valid = value is None or isinstance(value, str)
            if not valid:
                raise SystemExit(f"{path}: song {song_id}: invalid {key!r}: {value!r}")
    return overrides


def save_overrides(path, overrides):
    write_text(path, json.dumps(overrides, ensure_ascii=False, indent=2) + "\n")


def apply_links(song, old, fixes):
    """Keep the links a song already had, then apply the owner's settings."""
    for key, default in LINK_DEFAULTS.items():
        song[key] = (old or {}).get(key, default)
        if key in OWNER_FIELDS and key in fixes:
            song[key] = fixes[key]


def write_text(path, text):
    """Replace a file in one step, so an interruption never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".partial")
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def load_library(path):
    """Load the library without its sample songs, so that scans never keep them."""
    if path.exists():
        library = json.loads(path.read_text("utf-8"))
        library["songs"] = [s for s in library["songs"] if not s["id"].startswith("sample-")]
        return {**library, "sample": False}
    return {"version": 1, "sample": False, "songs": []}


def save_library(path, library):
    library["songs"].sort(key=lambda s: (s["events"], (s["title"] or "").casefold(), s["id"]))
    rows = ",\n".join(json.dumps(s, ensure_ascii=False, separators=(",", ":"))
                      for s in library["songs"])
    write_text(path, '{"version":1,"sample":%s,"songs":[\n%s\n]}\n'
               % (json.dumps(bool(library.get("sample"))), rows))


def chart_file(library_path, song_id):
    """The notes of one song, read by chart.html."""
    return library_path.parent / "charts" / f"{song_id}.json"


def audio_file(library_path, song_id):
    """The music of one song, made by render_audio.py and played by chart.html."""
    return library_path.parent / "audio" / f"{song_id}.mp3"


def write_chart_file(path, data):
    """Save {..., "charts": [...]} with one chart on each line."""
    dump = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    head = {key: value for key, value in data.items() if key != "charts"}
    text = dump(head)[:-1] + ',"charts":[\n' + ",\n".join(map(dump, data["charts"])) + "\n]}\n"
    if not path.exists() or path.read_text("utf-8") != text:
        write_text(path, text)


def save_chart_file(library_path, song, notes, fixes):
    """Write the notes of a song next to the library, or remove them if there are none."""
    path, audio = chart_file(library_path, song["id"]), audio_file(library_path, song["id"])
    if not any(notes) or fixes.get("audio_ok") is not True:
        audio.unlink(missing_ok=True)
    if not any(notes):
        path.unlink(missing_ok=True)
        return
    head = {"version": 1, "sample": song["id"].startswith("sample-"),
            **{k: song[k] for k in ("id", "title", "subtitle", "artist", "events")}}
    charts = [{**{k: chart.get(k) for k in CHART_PAGE_FIELDS}, **(data or {})}
              for chart, data in zip(song["charts"], notes)]
    if audio.exists() and path.exists():
        # The same ID means the same charts, so music that was made before still fits.
        for chart, old in zip(charts, json.loads(path.read_text("utf-8"))["charts"]):
            if chart["notes"] and old.get("audio"):
                chart["audio"] = old["audio"]
                head["credit"] = fixes.get("audio_credit")
    write_chart_file(path, {**head, "charts": charts})


def prune_chart_files(library_path, library):
    """Remove the notes and music of songs that are no longer in the library."""
    known = {song["id"] for song in library["songs"]}
    for pattern in ("charts/*.json", "audio/*.mp3"):
        for path in library_path.parent.glob(pattern):
            if path.stem not in known:
                path.unlink()


def load_index(work):
    """Local facts that do not belong on the website: source folders and chart hashes."""
    path = work / "index.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def save_index(work, index):
    write_text(work / "index.json", json.dumps(index, indent=1, sort_keys=True))


@contextmanager
def lock(work):
    """Stop scan and upload from changing the library at the same time."""
    work.mkdir(parents=True, exist_ok=True)
    with open(work / ".lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another scan or upload is already running.")
        yield
