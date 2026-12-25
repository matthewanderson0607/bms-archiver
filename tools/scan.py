#!/usr/bin/env python3
"""Extract event packages, read the charts and write data/library.json and data/charts/.

Each folder inside --packages is one event, named as it should appear on the
website. Run the same command again to continue after an interruption.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from pathlib import Path

import library as lib
from archives import UNSUPPORTED_EXTS, ArchiveError, extract, fix_name, is_archive
from bms_notes import read_notes
from bms_parser import CHART_EXTS, TEXT_FIELDS, parse_chart
from permissions import find_statements, is_readme

EXECUTABLES = {".exe", ".com", ".bat", ".cmd", ".msi", ".scr", ".vbs", ".ps1", ".js", ".jar",
               ".sh", ".dll", ".lnk", ".pif"}
MAX_NESTING = 6
REVIEW_COLUMNS = ["event", "source", "song_id", "file", "code", "field", "detail"]
CHART_FIELDS = ("title", "subtitle", "artist", "genre", "bpmMin", "bpmMax", "keys", "level",
                "difficulty")


def printable(value):
    """Text that can always be written as UTF-8, even for a broken file name."""
    fixed = fix_name(str(value))
    return fixed if fixed is not None else os.fsencode(str(value)).decode("utf-8", "backslashreplace")


def is_chart(name):
    return Path(name).suffix.lower() in CHART_EXTS and not name.startswith("._")


class EventScan:
    """Find and read every song of one event."""

    def __init__(self, name, folder, work):
        self.name, self.folder = name, folder
        self.out = work / "extracted" / name
        self.rows = []

    def note(self, source, code, detail="", field="", song="", file=""):
        self.rows.append(dict(zip(REVIEW_COLUMNS, (
            printable(v) for v in (self.name, source, song, file, code, field, detail)))))

    def label(self, path):
        for base in (self.out, self.folder):
            if path.is_relative_to(base):
                return str(path.relative_to(base))
        return str(path)

    def problems(self):
        return sum(row["code"] != "permission" for row in self.rows)

    def find(self, folder, extracted=False, nesting=0):
        """Yield song folders: the topmost folders that hold charts directly.

        Folders may be any number of levels deep. nesting counts archives inside archives.
        """
        entries = [p for p in sorted(folder.iterdir())
                   if not p.is_symlink() and not p.name.endswith(".partial")
                   and p.name != "__MACOSX"]
        files = [p for p in entries if p.is_file()]
        if any(is_chart(p.name) for p in files):
            if folder != self.folder:
                yield folder
                return
            self.note("", "loose_charts", "put these charts in a folder of their own")

        targets = [(p, extracted) for p in entries if p.is_dir()]
        for path in files:
            if path.suffix.lower() in EXECUTABLES:
                self.note(self.label(path), "executable", "not opened; may hold a song")
            elif is_readme(path.name):
                for text in find_statements(path):  # may cover every song below this folder
                    self.note(self.label(folder), "permission", text, file=path.name)
            elif path.suffix.lower() in UNSUPPORTED_EXTS:
                self.note(self.label(path), "unknown_format", "extract it yourself, then scan again")
            if not is_archive(path):
                continue
            if nesting >= MAX_NESTING:
                self.note(self.label(path), "archive_error", "archives nested too deeply")
                continue
            if extracted:
                dest = path.with_name(path.name + ".extracted")
            else:
                stat = path.stat()
                key = f"{self.label(path)}|{stat.st_size}|{stat.st_mtime_ns}"
                digest = hashlib.sha256(os.fsencode(key)).hexdigest()[:8]
                dest = self.out / f"{path.stem[:60]}-{digest}"
            marker = dest.with_name(dest.name + ".notes.json")
            if not dest.exists():
                print(f"  extracting {printable(self.label(path))}", flush=True)
                try:
                    notes = extract(path, dest)
                except ArchiveError as error:
                    self.note(self.label(path), "archive_error", error)
                    continue
                if notes:
                    marker.write_text(json.dumps(notes))
            if marker.exists():
                for text in json.loads(marker.read_text()):
                    self.note(self.label(path), "extract_note", text)
            if extracted:
                path.unlink()  # our own temporary copy, now fully extracted
            if (dest, True) not in targets:
                targets.append((dest, True))

        folders = {p for p in entries if p.is_dir()}
        for target, in_work in targets:
            before, found = self.problems(), False
            for song in self.find(target, in_work, nesting + (target not in folders)):
                found = True
                yield song
            if not found and self.problems() == before:
                self.note(self.label(target), "no_charts", "no chart files found")

    def read(self, folder):
        """Return (song, chart hashes, review notes, playable notes) for one song folder."""
        paths, notes = [], []
        for base, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d != "__MACOSX")
            for name in sorted(files):
                path = Path(base, name)
                if path.is_symlink():
                    continue
                if is_chart(name):
                    paths.append(path)
                elif path.suffix.lower() in EXECUTABLES:
                    notes.append(("executable", "", "included in the song, never run",
                                  str(path.relative_to(folder))))
                elif is_readme(name):
                    notes += [("permission", "mirror_ok", text, str(path.relative_to(folder)))
                              for text in find_statements(path)]
        charts, hashes, playable = [], [], []
        for path in paths:
            data = path.read_bytes()
            hashes.append(hashlib.sha256(data).hexdigest())
            chart, issues = parse_chart(data, path.suffix)
            file = printable(path.relative_to(folder))
            if not any(code == "unreadable" for code, _, _ in issues):
                data, more = read_notes(data, path.suffix, chart["keys"])
                issues += more
            else:
                data = None
            playable.append(data)
            charts.append({"file": file, **chart, "notes": data and data["notes"]})
            notes += [(code, field, detail, file) for code, field, detail in issues]
        hashes = sorted(set(hashes))
        song_id = hashlib.sha256("\n".join(hashes).encode()).hexdigest()[:16]
        return {"id": song_id, "charts": charts}, hashes, notes, playable


def _strip_chart_name(title):
    """'Song [ANOTHER]' -> 'Song', the usual way to write a chart name."""
    return re.sub(r"\s*(\[[^\[\]]*\]|\([^()]*\)|<[^<>]*>|【[^【】]*】|［[^［］]*］|-[^-]+-)\s*$",
                  "", title).strip()


def _strip_chart_author(artist):
    """'Name / obj: Other' -> 'Name'."""
    return re.sub(r"\s*[/／(\[,]*\s*\b(obj|note|notes|chart)\s*[.:：].*$", "", artist,
                  flags=re.IGNORECASE).strip()


def summarise(song, overrides):
    """Fill song-level fields from its charts. Return the fields that disagree."""
    conflicts = []
    for chart in song["charts"]:
        fixes = overrides.get("charts", {}).get(chart["file"], {})
        chart.update({k: v for k, v in fixes.items() if k in CHART_FIELDS})
    for field, strip in (("title", _strip_chart_name), ("subtitle", None),
                         ("artist", _strip_chart_author), ("genre", None)):
        values = list(dict.fromkeys(c[field] for c in song["charts"] if c[field]))
        if len(values) > 1 and strip:
            values = list(dict.fromkeys(filter(None, map(strip, values))))
        partial = field == "subtitle" and not all(c[field] for c in song["charts"])
        song[field] = values[0] if len(values) == 1 and not partial else None
        if field in overrides:
            song[field] = overrides[field]
        elif len(values) > 1 and field != "subtitle":  # subtitles often name the chart
            conflicts.append((field, " | ".join(values)))
    lows = [c["bpmMin"] for c in song["charts"] if c["bpmMin"] is not None]
    highs = [c["bpmMax"] for c in song["charts"] if c["bpmMax"] is not None]
    song["bpmMin"], song["bpmMax"] = min(lows, default=None), max(highs, default=None)
    return conflicts


def _resolved(field, file, overrides):
    fixes = overrides.get("charts", {}).get(file, {})
    if field == "bpm":
        return "bpmMin" in fixes and "bpmMax" in fixes
    return bool(field) and (field in fixes or field in overrides)


def _same_song_key(song):
    if not song["title"] or not song["artist"]:
        return None
    return tuple(unicodedata.normalize("NFKC", song[f]).casefold().strip()
                 for f in ("title", "artist"))


def scan_event(event, library, index, overrides, library_path, add=False):
    """Merge one event into the library and index. Songs from other events are kept.

    With `add`, so are the songs of this event that are no longer in the packages.
    """
    songs = {s["id"]: s for s in library["songs"]}
    previous = {i for i, s in songs.items() if event.name in s["events"]}
    owners = {}
    for song_id, entry in index.items():
        for digest in entry["charts"]:
            owners.setdefault(digest, set()).add(song_id)
    names = {}
    for song in songs.values():
        names.setdefault(_same_song_key(song), set()).add(song["id"])

    seen = {}
    for folder in event.find(event.folder):
        source = event.label(folder)
        song, hashes, notes, playable = event.read(folder)
        song_id = song["id"]
        if song_id in seen:
            event.note(source, "duplicate_removed", f"same charts as {seen[song_id]}", song=song_id)
            continue
        seen[song_id] = source
        fixes = overrides.get(song_id, {})
        for code, field, detail, file in notes:
            if not _resolved(field, file, fixes):
                event.note(source, code, detail, field, song_id, file)
        for field, detail in summarise(song, fixes):
            event.note(source, "conflict", detail, field, song_id)

        if fixes.get("chart_view") is False:  # withdrawn by the owner
            playable = [None] * len(playable)
            for chart in song["charts"]:
                chart["notes"] = None

        old = songs.get(song_id)
        others = [e for e in old["events"] if e != event.name] if old else []
        if others:
            event.note(source, "duplicate_removed", "same charts as in " + ", ".join(others),
                       song=song_id)
        similar = set().union(*(owners.get(h, set()) for h in hashes))
        if _same_song_key(song):
            similar |= names.get(_same_song_key(song), set())
        similar = sorted(i for i in similar if i != song_id and i in songs)
        if similar:
            event.note(source, "possible_duplicate", "kept both; compare with " + ", ".join(similar),
                       song=song_id)

        songs[song_id] = {
            "id": song_id, **{f: song[f] for f in TEXT_FIELDS},
            "events": sorted({*others, event.name}),
            "bpmMin": song["bpmMin"], "bpmMax": song["bpmMax"],
            "charts": song["charts"],
        }
        lib.apply_links(songs[song_id], old, fixes)
        lib.save_chart_file(library_path, songs[song_id], playable, fixes)
        entry = index.setdefault(song_id, {})
        if not (others and "source" in entry and Path(entry["source"]).is_dir()):
            entry["source"] = str(folder.absolute())
        entry["charts"] = hashes
        for digest in hashes:
            owners.setdefault(digest, set()).add(song_id)
        names.setdefault(_same_song_key(song), set()).add(song_id)

    for song_id in set() if add else previous - set(seen):
        song = songs[song_id]
        if song["drive_file_id"] or song["direct_url"] or song["official_url"]:
            event.note("", "source_missing", "has links but was not found now; kept", song=song_id)
        elif len(song["events"]) > 1:
            song["events"].remove(event.name)
            path = lib.chart_file(library_path, song_id)
            if path.exists():
                saved = json.loads(path.read_text("utf-8"))
                lib.write_chart_file(path, {**saved, "events": song["events"]})
        else:
            del songs[song_id]
            index.pop(song_id, None)
    library["songs"] = list(songs.values())
    return len(seen)


def load_review(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def save_review(path, rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, REVIEW_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        # A leading quote stops spreadsheet programs from running a title as a formula.
        writer.writerow({k: "'" + v if v and v[0] in "=+-@" else v for k, v in row.items()})
    lib.write_text(path, "\ufeff" + out.getvalue())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, default=lib.ROOT / "packages",
                        help="folder with one subfolder per event (default: packages/)")
    parser.add_argument("--event", action="append", help="only scan this event (repeatable)")
    parser.add_argument("--add", action="store_true",
                        help="keep songs whose packages are gone (default: remove those without links)")
    parser.add_argument("--review", type=Path, default=lib.ROOT / "review.csv")
    lib.add_common_arguments(parser)
    args = parser.parse_args(argv)
    if not args.packages.is_dir():
        parser.error(f"no such folder: {args.packages}")
    events = sorted(p for p in args.packages.iterdir() if p.is_dir() and not p.name.startswith("."))
    unknown = set(args.event or []) - {p.name for p in events}
    if unknown:
        parser.error("no such event folder: " + ", ".join(sorted(unknown)))
    if args.event:
        events = [p for p in events if p.name in args.event]
    if not events:
        parser.error(f"no event folders in {args.packages}")
    for path in sorted(args.packages.iterdir()):
        if path.is_file() and is_archive(path):
            print(f"Ignored {printable(path.name)}: move it into a folder named after its event")
    overrides = lib.load_overrides(args.overrides)

    with lib.lock(args.work):
        library, index = lib.load_library(args.library), lib.load_index(args.work)
        for folder in events:
            print(f"Scanning {folder.name}", flush=True)
            event = EventScan(folder.name, folder, args.work)
            count = scan_event(event, library, index, overrides, args.library, args.add)
            review = [r for r in load_review(args.review) if r["event"] != folder.name]
            # Saved after each event, so an interruption loses little.
            save_review(args.review, review + event.rows)
            lib.save_index(args.work, index)
            lib.save_library(args.library, library)
            lib.prune_chart_files(args.library, library)
            print(f"  {count} songs, {len(event.rows)} review rows", flush=True)
    print(f"Library: {len(library['songs'])} songs in {args.library}")


if __name__ == "__main__":
    main()
