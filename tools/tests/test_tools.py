"""Run with: python3 -m unittest discover -s tools/tests

All charts here are tiny files written by the tests. No network, no Google Drive.
"""
import contextlib
import csv
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import archives
import scan
import upload
from bms_parser import decode_bytes, parse_chart


def bms(title="テスト曲", artist="作者", genre="TEST", bpm="150", level="7", notes="#00111:01\n#00118:01",
        extra="", encoding="cp932"):
    head = [f"#{k} {v}" for k, v in (("TITLE", title), ("ARTIST", artist), ("GENRE", genre),
                                     ("BPM", bpm), ("PLAYLEVEL", level)) if v is not None]
    return "\r\n".join(head + [extra, notes, ""]).encode(encoding)


def sjis_zip(path, files):
    """Write a ZIP with raw Shift-JIS names and no Unicode flag, like old Windows tools."""
    names = {}
    with zipfile.ZipFile(path, "w") as out:
        for number, (name, data) in enumerate(files.items()):
            raw = name.encode("cp932")
            placeholder = f"{number:02d}".ljust(len(raw), "_")
            names[placeholder.encode()] = raw
            out.writestr(placeholder, data)
    data = path.read_bytes()
    for placeholder, raw in names.items():
        data = data.replace(placeholder, raw)
    path.write_bytes(data)


class ParserTest(unittest.TestCase):
    def codes(self, issues):
        return {(code, field) for code, field, _ in issues}

    def test_basic_shift_jis(self):
        chart, issues = parse_chart(bms(extra="#SUBTITLE [ソ能表]"), ".bme")
        self.assertEqual(chart, {"title": "テスト曲", "subtitle": "[ソ能表]", "artist": "作者",
                                 "genre": "TEST", "bpmMin": 150, "bpmMax": 150, "keys": 7, "level": 7})
        self.assertEqual(issues, [])

    def test_encodings(self):
        for data in (bms(encoding="utf-8"), bms(encoding="utf-8-sig"), bms(encoding="utf-16")):
            self.assertEqual(parse_chart(data, ".bms")[0]["title"], "テスト曲")
        self.assertEqual(decode_bytes("ﾃｱ".encode("cp932")), "ﾃｱ")

    def test_korean_is_reviewed_not_guessed(self):
        chart, issues = parse_chart(bms(title="하늘", artist="a", encoding="euc_kr"), ".bms")
        self.assertIsNone(chart["title"])
        self.assertIn(("encoding", "title"), self.codes(issues))
        self.assertEqual(chart["artist"], "a")

    def test_bpm_changes(self):
        extra = "#BPM01 75.5\n#BPM0a 300\n#00203:00C8\n#00308:01\n#00408:0A"
        chart, issues = parse_chart(bms(extra=extra), ".bms")
        self.assertEqual((chart["bpmMin"], chart["bpmMax"]), (75.5, 300))
        self.assertEqual(issues, [])

    def test_bpm_replaced_at_start(self):
        chart, _ = parse_chart(bms(bpm="130", extra="#00003:B4"), ".bms")
        self.assertEqual((chart["bpmMin"], chart["bpmMax"]), (180, 180))

    def test_base62_bpm(self):
        extra = "#BASE 62\n#BPM0a 100\n#BPM0A 200\n#00208:0a"
        chart, _ = parse_chart(bms(extra=extra), ".bms")
        self.assertEqual((chart["bpmMin"], chart["bpmMax"]), (100, 150))

    def test_keys(self):
        for notes, ext, keys in (("#00111:01", ".bms", 5), ("#00119:01", ".bme", 7),
                                 ("#00111:01\n#00121:01", ".bms", 10), ("#00128:01", ".bme", 14),
                                 ("#00158:0101", ".bme", 7), ("#00111:01\n#00125:01", ".pms", 9),
                                 ("#00111:01\n#00118:0000", ".bms", 5)):
            self.assertEqual(parse_chart(bms(notes=notes), ext)[0]["keys"], keys, notes)

    def test_missing_and_invalid(self):
        chart, issues = parse_chart(bms(title=None, genre=None, bpm="fast", level="☆12", notes=""), ".bms")
        for field in ("title", "genre", "bpmMin", "bpmMax", "keys", "level"):
            self.assertIsNone(chart[field], field)
        self.assertLessEqual({("missing", "title"), ("missing", "genre"), ("invalid", "bpm"),
                              ("missing", "keys"), ("invalid", "level")}, self.codes(issues))

    def test_random_header(self):
        extra = "#RANDOM 2\n#IF 1\n#TITLE Hidden\n#GENRE Hidden\n#ENDIF"
        chart, _ = parse_chart(bms(genre=None, extra=extra), ".bms")
        self.assertEqual((chart["title"], chart["genre"]), ("テスト曲", None))

    def test_bmson(self):
        root = {"info": {"title": "曲", "artist": "a", "genre": "g", "level": 5, "init_bpm": 120,
                         "mode_hint": "beat-14k"}, "bpm_events": [{"y": 960, "bpm": 240}]}
        chart, issues = parse_chart(json.dumps(root).encode(), ".bmson")
        self.assertEqual((chart["title"], chart["keys"], chart["bpmMin"], chart["bpmMax"]),
                         ("曲", 14, 120, 240))
        self.assertEqual(issues, [])
        for bad in (b"{", b"[]", b'{"info": 1}', b"\xff"):
            self.assertEqual(parse_chart(bad, ".bmson")[1][0][0], "unreadable")


class ToolTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.packages, self.work = self.root / "packages", self.root / "work"
        self.event = self.packages / "Event A"
        self.event.mkdir(parents=True)
        self.common = ["--work", str(self.work), "--library", str(self.root / "library.json")]

    def scan(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()):
            scan.main(["--packages", str(self.packages), "--review", str(self.root / "review.csv"),
                       "--overrides", str(self.root / "overrides.json"), *self.common, *extra])
        return self.songs()

    def songs(self):
        return json.loads((self.root / "library.json").read_text("utf-8"))["songs"]

    def review(self):
        with open(self.root / "review.csv", encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def codes(self):
        return {row["code"] for row in self.review()}

    def upload(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return upload.main([*self.common, *extra])


class ScanTest(ToolTest):
    def test_nested_shift_jis_zip(self):
        inner = self.root / "inner.zip"
        sjis_zip(inner, {"ソング/譜面表.bms": bms(), "ソング/音.wav": b"RIFF"})
        with zipfile.ZipFile(self.event / "package.zip", "w") as out:
            out.write(inner, "entries/01.zip")
        first = self.scan()
        self.assertEqual(first[0]["charts"][0]["file"], "譜面表.bms")
        self.assertEqual(first[0]["events"], ["Event A"])
        self.assertTrue(list(self.work.rglob("ソング/音.wav")))
        with mock.patch.object(scan, "extract", side_effect=AssertionError("extracted twice")):
            self.assertEqual(self.scan(), first)

    def test_resume_after_interruption(self):
        for name in ("a", "b"):
            with zipfile.ZipFile(self.event / f"{name}.zip", "w") as out:
                out.writestr("x.bms", bms(title=name))
        real, calls = scan.extract, []

        def interrupted(path, dest):
            calls.append(path.name)
            if len(calls) == 2:
                dest.with_name(dest.name + ".partial").mkdir()
                raise KeyboardInterrupt
            return real(path, dest)

        with mock.patch.object(scan, "extract", interrupted), self.assertRaises(KeyboardInterrupt):
            self.scan()
        with mock.patch.object(scan, "extract", side_effect=real) as again:
            self.assertEqual([s["title"] for s in self.scan()], ["a", "b"])
        self.assertEqual(again.call_count, 1)

    def test_bad_archives_are_reviewed(self):
        (self.event / "broken.zip").write_bytes(b"PK\x03\x04 nothing")
        with zipfile.ZipFile(self.event / "unsafe.zip", "w") as out:
            out.writestr("../../escape.bms", bms())
        with zipfile.ZipFile(self.event / "empty.zip", "w") as out:
            out.writestr("readme.txt", "hi")
        self.assertEqual(self.scan(), [])
        rows = {r["source"]: r["code"] for r in self.review()}
        self.assertEqual(rows["broken.zip"], "archive_error")
        self.assertEqual(rows["unsafe.zip"], "archive_error")
        self.assertIn("no_charts", rows.values())
        self.assertFalse(list(self.root.rglob("escape.bms")))

    def test_programs_are_never_run(self):
        song = self.event / "song"
        song.mkdir()
        (song / "a.bms").write_bytes(bms())
        for path in (song / "setup.exe", self.event / "sfx.exe"):
            path.write_text(f"#!/bin/sh\ntouch {self.root}/ran\n")
            path.chmod(0o755)
        self.scan()
        self.assertFalse((self.root / "ran").exists())
        self.assertEqual([r["code"] for r in self.review()], ["executable", "executable"])

    def test_song_fields_and_conflicts(self):
        song = self.event / "song"
        song.mkdir()
        (song / "n.bms").write_bytes(bms(title="曲 [NORMAL]", artist="作者", genre="A"))
        (song / "h.bms").write_bytes(bms(title="曲 [HYPER]", artist="作者 / obj: X", genre="B", bpm="200"))
        found = self.scan()[0]
        self.assertEqual((found["title"], found["artist"], found["genre"]), ("曲", "作者", None))
        self.assertEqual((found["bpmMin"], found["bpmMax"]), (150, 200))
        self.assertEqual([(r["code"], r["field"]) for r in self.review()], [("conflict", "genre")])
        (self.root / "overrides.json").write_text(json.dumps({found["id"]: {"genre": "B"}}))
        self.assertEqual(self.scan()[0]["genre"], "B")
        self.assertEqual(self.review(), [])

    def test_duplicates(self):
        other = self.packages / "Event B"
        for folder, files in ((self.event / "one", {"a.bms": bms()}),
                              (self.event / "copy", {"renamed.bms": bms()}),
                              (other / "again", {"a.bms": bms()}),
                              (other / "newer", {"a.bms": bms(), "b.bms": bms(level="9")})):
            folder.mkdir(parents=True)
            for name, data in files.items():
                (folder / name).write_bytes(data)
        songs = self.scan()
        self.assertEqual(sorted(s["events"] for s in songs), [["Event A", "Event B"], ["Event B"]])
        self.assertLessEqual({"duplicate_removed", "possible_duplicate"}, self.codes())
        ids = {s["id"] for s in songs}
        self.assertEqual({s["id"] for s in self.scan("--event", "Event B")}, ids)
        self.assertIn("Event A", {r["event"] for r in self.review()})
        (other / "again").rename(other / "moved")
        self.assertEqual({s["id"] for s in self.scan()}, ids)

    def test_sample_library_is_replaced(self):
        (self.root / "library.json").write_text('{"sample": true, "songs": [{"id": "x"}]}')
        (self.event / "song").mkdir()
        (self.event / "song" / "a.bms").write_bytes(bms())
        self.assertEqual(len(self.scan()), 1)
        self.assertFalse(json.loads((self.root / "library.json").read_text())["sample"])

    def test_undecodable_loose_name(self):
        song = self.event / "song"
        song.mkdir()
        with open(os.fsencode(song) + b"/" + "譜面.bms".encode("cp932"), "wb") as out:
            out.write(bms())
        self.assertEqual(self.scan()[0]["charts"][0]["file"], "譜面.bms")

    @unittest.skipUnless(shutil.which("7z"), "needs 7z")
    def test_external_tools(self):
        source = self.root / "src" / "曲"
        source.mkdir(parents=True)
        (source / "a.bms").write_bytes(bms(title="七"))
        (source / "link").symlink_to("/etc/passwd")
        for number, options in enumerate((["-t7z"], ["-tzip", "-mm=Deflate64"], ["-t7z", "-v200b"])):
            (source / "a.bms").write_bytes(bms(title=f"七{number}"))
            suffix = "zip" if "-tzip" in options else "7z"
            subprocess.run(["7z", "a", "-snl", *options, str(self.event / f"{number}.{suffix}"), "曲"],
                           cwd=source.parent, check=True, stdout=subprocess.DEVNULL)
        self.assertEqual([s["title"] for s in self.scan()], ["七0", "七1", "七2"])
        self.assertFalse([p for p in (self.work / "extracted").rglob("*") if p.is_symlink()])

    def test_split_archives_use_first_part(self):
        names = {"a.part1.rar": True, "a.part02.rar": False, "a.7z.001": True, "a.7z.002": False,
                 "a.r00": False, "a.zip": True}
        for name, expected in names.items():
            self.assertEqual(archives.is_archive(Path(name)), expected, name)


FAKE_RCLONE = '''#!%s
import hashlib, json, os, shutil, sys
drive = os.environ["FAKE_DRIVE"]
args = [a for a in sys.argv[1:] if not a.startswith("--")]
with open(drive + "/log", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
path = os.path.join(drive, args[-1].split(":", 1)[1])
if args[0] == "copyto":
    if os.environ.get("FAKE_FAIL"):
        sys.exit("quota exceeded")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copy(args[1], path)
elif args[0] == "lsjson":
    data = open(path, "rb").read()
    print(json.dumps({"ID": "id-" + hashlib.md5(path.encode()).hexdigest(), "Size": len(data),
                      "Hashes": {"md5": os.environ.get("FAKE_MD5") or hashlib.md5(data).hexdigest()}}))
else:
    sys.exit("unexpected command")
''' % sys.executable


class UploadTest(ToolTest):
    def setUp(self):
        super().setUp()
        binary = self.root / "bin"
        self.drive = self.root / "drive"
        binary.mkdir()
        self.drive.mkdir()
        (binary / "rclone").write_text(FAKE_RCLONE)
        (binary / "rclone").chmod(0o755)
        environment = mock.patch.dict(os.environ, {
            "PATH": f"{binary}:{os.environ['PATH']}", "FAKE_DRIVE": str(self.drive)})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("a", "b"):
            (self.event / name).mkdir()
            (self.event / name / "譜面.bms").write_bytes(bms(title=f"曲/{name}"))
        self.scan()

    def log(self):
        path = self.drive / "log"
        return path.read_text().splitlines() if path.exists() else []

    def test_upload_and_resume(self):
        self.assertEqual(self.upload("--limit", "1"), 0)
        self.assertEqual([bool(s["drive"]) for s in self.songs()], [True, False])
        self.assertEqual(self.upload(), 0)
        self.assertEqual(sum(line.startswith("copyto") for line in self.log()), 2)
        self.assertNotIn("link", {line.split()[0] for line in self.log()})
        stored = sorted((self.drive / "BMS").iterdir())
        self.assertEqual(len(stored), 2)
        self.assertEqual({s["drive"]["size"] for s in self.songs()}, {p.stat().st_size for p in stored})
        with zipfile.ZipFile(stored[0]) as content:
            self.assertEqual([n.split("/")[1] for n in content.namelist()], ["譜面.bms"])
        self.assertEqual(list((self.work / "zips").iterdir()), [])
        before = self.songs()
        self.assertEqual(self.scan(), before)  # a new scan keeps the Drive records

    def test_failures_leave_no_record(self):
        for name in ("FAKE_FAIL", "FAKE_MD5"):
            with mock.patch.dict(os.environ, {name: "1"}):
                self.assertEqual(self.upload(), 1)
            self.assertEqual([s["drive"] for s in self.songs()], [None, None])

    def test_dry_run_and_redo(self):
        self.upload("--dry-run")
        self.assertEqual(self.log(), [])
        self.upload()
        self.upload("--redo", self.songs()[0]["id"])
        self.assertEqual(sum(line.startswith("copyto") for line in self.log()), 3)


if __name__ == "__main__":
    unittest.main()
