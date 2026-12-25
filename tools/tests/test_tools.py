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
import tarfile
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import archives
import drive
import permissions
import scan
import takedown
import upload
from bms_parser import decode_bytes, parse_chart


def bms(title="テスト曲", artist="作者", genre="TEST", bpm="150", level="7", difficulty="3",
        notes="#00111:01\n#00118:01", extra="", encoding="cp932"):
    head = [f"#{k} {v}" for k, v in (("TITLE", title), ("ARTIST", artist), ("GENRE", genre),
                                     ("BPM", bpm), ("PLAYLEVEL", level),
                                     ("DIFFICULTY", difficulty)) if v is not None]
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
                                 "genre": "TEST", "bpmMin": 150, "bpmMax": 150, "keys": 7, "level": 7,
                                 "difficulty": 3})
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

    def test_difficulty(self):
        for text, value, code in (("1", 1, None), ("5", 5, None), ("0", None, "invalid"),
                                  ("6", None, "invalid"), ("2.5", None, "invalid"),
                                  ("HYPER", None, "invalid"), (None, None, "missing")):
            chart, issues = parse_chart(bms(difficulty=text), ".bms")
            self.assertEqual(chart["difficulty"], value, text)
            self.assertEqual(self.codes(issues), {(code, "difficulty")} if code else set(), text)

    def test_random_header(self):
        extra = "#RANDOM 2\n#IF 1\n#TITLE Hidden\n#GENRE Hidden\n#ENDIF"
        chart, _ = parse_chart(bms(genre=None, extra=extra), ".bms")
        self.assertEqual((chart["title"], chart["genre"]), ("テスト曲", None))

    def test_bmson(self):
        root = {"info": {"title": "曲", "artist": "a", "genre": "g", "level": 5, "init_bpm": 120,
                         "mode_hint": "beat-14k", "chart_name": "Another"}, "bpm_events": [{"y": 960, "bpm": 240}]}
        chart, issues = parse_chart(json.dumps(root).encode(), ".bmson")
        self.assertEqual((chart["title"], chart["keys"], chart["bpmMin"], chart["bpmMax"]),
                         ("曲", 14, 120, 240))
        self.assertEqual(chart["difficulty"], 4)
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
        self.common = ["--work", str(self.work), "--library", str(self.root / "library.json"),
                       "--overrides", str(self.root / "overrides.json")]

    def scan(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()):
            scan.main(["--packages", str(self.packages), "--review", str(self.root / "review.csv"), *self.common, *extra])
        return self.songs()

    def songs(self):
        return json.loads((self.root / "library.json").read_text("utf-8"))["songs"]

    def review(self):
        with open(self.root / "review.csv", encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def codes(self):
        return {row["code"] for row in self.review()}

    def override(self, song_id, **values):
        path = self.root / "overrides.json"
        overrides = json.loads(path.read_text()) if path.exists() else {}
        overrides.setdefault(song_id, {}).update(values)
        path.write_text(json.dumps(overrides))

    def run_tool(self, tool, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return tool.main([*self.common, *args])

    def upload(self, *extra):
        return self.run_tool(upload, *extra)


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
        (self.root / "library.json").write_text('{"sample": true, "songs": [{"id": "sample-x"}]}')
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

    @unittest.skipUnless(shutil.which("7z"), "needs 7z")
    def test_deep_folders_and_mixed_archives(self):
        """package.7z > folders > tar.gz > folders > zip without an extension > folders > song"""
        inner = self.root / "inner"
        with zipfile.ZipFile(inner, "w") as out:
            out.writestr("a/b/c/song/a.bms", bms(title="deep"))
        middle = self.root / "middle.tar.gz"
        with tarfile.open(middle, "w:gz") as out:
            out.add(inner, "d/e/f/g/entry_01")
        source = self.root / "src" / "1" / "2" / "3" / "4" / "5" / "6" / "7" / "8"
        source.mkdir(parents=True)
        shutil.move(middle, source / "middle.tar.gz")
        (source / "other.gca").write_bytes(b"GCA")
        loose = self.event / "x" / "y" / "z" / "w" / "v" / "u" / "t" / "loose"
        loose.mkdir(parents=True)
        (loose / "a.bms").write_bytes(bms(title="loose"))
        # Stored, so the ZIP inside sits unchanged near the end of the 7z file.
        subprocess.run(["7z", "a", "-mx0", str(self.event / "package.7z"), "1"],
                       cwd=self.root / "src", check=True, stdout=subprocess.DEVNULL)
        first = self.scan()
        self.assertEqual([s["title"] for s in first], ["deep", "loose"])
        self.assertEqual([r["code"] for r in self.review()], ["unknown_format"])
        with mock.patch.object(scan, "extract", side_effect=AssertionError("extracted twice")):
            self.assertEqual(self.scan(), first)

    @unittest.skipUnless(shutil.which("7z"), "needs 7z")
    def test_stored_zip_inside_7z_is_not_taken_for_a_zip(self):
        with zipfile.ZipFile(self.root / "song.zip", "w") as out:
            out.writestr("song/a.bms", bms())
        subprocess.run(["7z", "a", "-mx0", str(self.event / "p.7z"), "song.zip"],
                       cwd=self.root, check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(len(self.scan()), 1)
        self.assertTrue(list((self.work / "extracted").rglob("song.zip.extracted")))

    @unittest.skipUnless(shutil.which("7z"), "needs 7z")
    def test_stops_when_a_package_cannot_fit(self):
        (self.root / "a.bms").write_bytes(bms() * 100)
        subprocess.run(["7z", "a", str(self.event / "p.7z"), "a.bms"], cwd=self.root, check=True,
                       stdout=subprocess.DEVNULL)
        with mock.patch.object(archives.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            with self.assertRaisesRegex(SystemExit, "free space"):
                self.scan()

    def test_redistribution_statements_go_to_review(self):
        song = self.event / "pack" / "song"
        song.mkdir(parents=True)
        (song / "a.bms").write_bytes(bms())
        (song / "readme.txt").write_bytes("はじめに\n禁止事項\n・無断での再配布\n以上".encode("cp932"))
        (self.event / "pack" / "README").write_text("You may redistribute this pack.")
        found = self.scan()[0]
        self.assertIs(found["mirror_ok"], False)
        self.assertIsNone(found["permission_note"])
        rows = {r["song_id"]: r for r in self.review()}
        self.assertEqual({r["code"] for r in rows.values()}, {"permission"})
        self.assertEqual(rows[found["id"]]["detail"], "禁止事項 / ・無断での再配布 / 以上")
        self.assertIn("redistribute", rows[""]["detail"])
        self.override(found["id"], mirror_ok=False)  # reviewed
        self.scan()
        self.assertEqual([r["song_id"] for r in self.review()], [""])

    def test_statement_encodings(self):
        path = self.root / "readme.txt"
        for text, encoding in (("再配布は自由です", "cp932"), ("再配布は自由です", "utf-8-sig"),
                               ("再配布は自由です", "utf-16"), ("재배포 금지", "cp949"),
                               ("Do not reupload.", "ascii")):
            path.write_bytes(text.encode(encoding))
            self.assertEqual(permissions.find_statements(path), [text])
        path.write_text("Try the MIRROR option!", "utf-8")
        self.assertEqual(permissions.find_statements(path), [])

    def test_add_keeps_songs_without_packages(self):
        with zipfile.ZipFile(self.event / "one.zip", "w") as out:
            out.writestr("a.bms", bms(title="One"))
        self.scan()
        (self.event / "one.zip").unlink()
        with zipfile.ZipFile(self.event / "two.zip", "w") as out:
            out.writestr("a.bms", bms(title="Two"))
        self.assertEqual({s["title"] for s in self.scan("--add")}, {"One", "Two"})
        self.assertEqual(len(list((self.root / "charts").iterdir())), 2)
        self.assertEqual([s["title"] for s in self.scan()], ["Two"])
        self.assertEqual(len(list((self.root / "charts").iterdir())), 1)

    def test_owner_links_survive_scans(self):
        (self.event / "song").mkdir()
        (self.event / "song" / "a.bms").write_bytes(bms())
        song = self.scan()[0]
        self.assertEqual({k: song[k] for k in scan.lib.LINK_DEFAULTS}, scan.lib.LINK_DEFAULTS)
        self.override(song["id"], official_url="https://example.com/a")
        library = json.loads((self.root / "library.json").read_text())
        library["songs"][0]["direct_url"] = "https://example.com/a.zip"  # edited by hand
        (self.root / "library.json").write_text(json.dumps(library))
        song = self.scan()[0]
        self.assertEqual((song["direct_url"], song["official_url"]),
                         ("https://example.com/a.zip", "https://example.com/a"))
        for bad in ({"mirror_ok": "true"}, {"direct_url": "javascript:x"}, {"mirorr_ok": True}):
            (self.root / "overrides.json").write_text(json.dumps({song["id"]: bad}))
            with self.assertRaises(SystemExit):
                self.scan()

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
path = os.path.join(drive, args[-1].split(":", 1)[-1])
if args[0] == "copyto":
    if os.environ.get("FAKE_FAIL"):
        sys.exit("quota exceeded")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copy(args[1], path)
elif args[0] == "config":
    print(json.dumps({"gdrive": {"type": "drive", "token": json.dumps({"access_token": "secret"})}}))
elif args[0] in ("lsf", "mkdir"):
    pass
elif args[0] == "lsjson" and "--dirs-only" in sys.argv:
    print(json.dumps([{"Name": "Other", "ID": "other"}, {"Name": "BMS", "ID": "folder"}]))
elif args[0] == "lsjson":
    data = open(path, "rb").read()
    print(json.dumps({"ID": "id-" + hashlib.md5(path.encode()).hexdigest(), "Size": len(data),
                      "Hashes": {"md5": os.environ.get("FAKE_MD5") or hashlib.md5(data).hexdigest()}}))
else:
    sys.exit("unexpected command")
''' % sys.executable


class FakeDrive(BaseHTTPRequestHandler):
    """The permission calls of the Drive API. server.shared maps file IDs to roles."""

    def reply(self, code, body=None):
        self.send_response(code)
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def handle_call(self):
        parts = self.path.split("?")[0].strip("/").split("/")
        file_id, state = parts[0], self.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        state.calls.append((self.command, file_id))
        if self.headers["Authorization"] != "Bearer secret":
            return self.reply(401, {})
        if state.fail:
            return self.reply(403, {"error": {"message": "denied"}})
        if self.command == "GET":
            found = [{"id": "owner", "type": "user", "role": "owner"}]
            if file_id in state.shared:
                found.append({"id": "anyoneWithLink", "type": "anyone", "role": state.shared[file_id]})
            return self.reply(200, {"permissions": found})
        if self.command == "POST":
            sent = json.loads(body)
            assert sent == {"type": "anyone", "role": "reader", "allowFileDiscovery": False}
            state.shared[file_id] = "reader"
            return self.reply(200, {})
        assert parts[2] == "anyoneWithLink"
        if file_id not in state.inherited:
            state.shared.pop(file_id)
        return self.reply(204)

    do_GET = do_POST = do_DELETE = handle_call

    def log_message(self, *args):
        pass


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
        self.api = HTTPServer(("127.0.0.1", 0), FakeDrive)
        self.api.shared, self.api.inherited, self.api.calls, self.api.fail = {}, set(), [], False
        threading.Thread(target=self.api.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.api.server_close)
        self.addCleanup(self.api.shutdown)
        address = mock.patch.object(drive, "API", f"http://127.0.0.1:{self.api.server_port}/")
        address.start()
        self.addCleanup(address.stop)
        for name in ("a", "b"):
            (self.event / name).mkdir()
            (self.event / name / "譜面.bms").write_bytes(bms(title=f"曲/{name}"))
        self.scan()

    def log(self):
        path = self.drive / "log"
        return path.read_text().splitlines() if path.exists() else []

    def test_upload_and_resume(self):
        self.assertEqual(self.upload("--limit", "1"), 0)
        self.assertEqual([bool(s["drive_file_id"]) for s in self.songs()], [True, False])
        self.assertEqual(self.upload(), 0)
        self.assertEqual(sum(line.startswith("copyto") for line in self.log()), 2)
        self.assertNotIn("link", {line.split()[0] for line in self.log()})
        stored = sorted((self.drive / "BMS").iterdir())
        self.assertEqual(len(stored), 2)
        self.assertEqual({s["size"] for s in self.songs()}, {p.stat().st_size for p in stored})
        with zipfile.ZipFile(stored[0]) as content:
            self.assertEqual([n.split("/")[1] for n in content.namelist()], ["譜面.bms"])
        self.assertEqual(list((self.work / "zips").iterdir()), [])
        before = self.songs()
        self.assertEqual(self.scan(), before)  # a new scan keeps the Drive records

    def test_failures_leave_no_record(self):
        for name in ("FAKE_FAIL", "FAKE_MD5"):
            with mock.patch.dict(os.environ, {name: "1"}):
                self.assertEqual(self.upload(), 1)
            self.assertEqual([s["drive_file_id"] for s in self.songs()], [None, None])

    def test_dry_run_and_redo(self):
        self.upload("--dry-run")
        self.assertEqual(self.log(), [])
        self.upload()
        self.upload("--redo", self.songs()[0]["id"])
        self.assertEqual(sum(line.startswith("copyto") for line in self.log()), 3)

    def test_only_allowed_files_are_shared(self):
        allowed, private = self.songs()
        self.override(allowed["id"], mirror_ok=True, permission_note="readme allows it")
        self.assertEqual(self.upload(), 0)
        allowed, private = self.songs()
        self.assertEqual(self.api.shared, {allowed["drive_file_id"]: "reader"})
        self.assertEqual((allowed["mirror_ok"], private["mirror_ok"]), (True, False))
        self.api.calls.clear()
        self.assertEqual(self.upload(), 0)
        self.assertEqual(self.api.calls, [])  # nothing changed, nothing asked
        self.override(private["id"], mirror_ok=True)  # allowed after the upload
        self.override(allowed["id"], mirror_ok=False)
        self.assertEqual(self.upload("--limit", "0"), 0)
        self.assertEqual(self.api.shared, {private["drive_file_id"]: "reader"})
        self.assertNotIn(("POST", "folder"), self.api.calls)

    def test_public_folder_stops_the_upload(self):
        self.api.shared["folder"] = "reader"
        self.assertEqual(self.upload(), 1)
        self.assertFalse((self.drive / "BMS").exists())
        self.assertEqual(self.api.shared, {"folder": "reader"})

    def test_takedown(self):
        song = self.songs()[0]
        self.override(song["id"], mirror_ok=True, direct_url="https://example.com/a.zip",
                      official_url="https://example.com/a")
        self.upload()
        file_id = self.songs()[0]["drive_file_id"]
        self.assertIn(file_id, self.api.shared)

        self.api.fail = True  # Drive refuses: the button goes, and the failure is reported
        self.assertEqual(self.run_tool(takedown, song["id"]), 1)
        self.assertIs(self.songs()[0]["mirror_ok"], False)
        self.assertIn(file_id, self.api.shared)
        self.api.fail = False
        self.assertEqual(self.run_tool(takedown, song["id"], "--note", "Removed on request"), 0)
        self.assertEqual(self.api.shared, {})

        self.scan()
        self.assertEqual(self.upload(), 0)
        song = self.songs()[0]
        self.assertEqual((song["direct_url"], song["mirror_ok"], song["official_url"],
                          song["permission_note"], song["drive_file_id"], self.api.shared),
                         (None, False, "https://example.com/a", "Removed on request", file_id, {}))

    def test_inherited_sharing_is_reported(self):
        self.upload()
        song = self.songs()[0]
        self.api.shared[song["drive_file_id"]] = "reader"
        self.api.inherited.add(song["drive_file_id"])
        self.assertEqual(self.run_tool(takedown, song["id"]), 1)


if __name__ == "__main__":
    unittest.main()
