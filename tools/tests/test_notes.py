import json
import random
import sys
import unittest
import zipfile
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan
import takedown
from bms_notes import read_notes
from bms_parser import CHART_EXTS, parse_chart
from test_tools import ToolTest, bms, sjis_zip

REFERENCE = Path(__file__).resolve().parents[2] / "work" / "ref"  # the owner's own files, never committed


def unpack(measures):
    """Turn the saved strings back into (lane, measure, fraction)."""
    out = []
    for measure, text in enumerate(measures):
        for word in text.split():
            lane, division, places = word.split(":")
            width = next(w for w in range(1, 9) if 36 ** w >= int(division))
            out += [(int(lane), measure, Fraction(int(places[i:i + width], 36), int(division)))
                    for i in range(0, len(places), width)]
    return sorted(out)


class NotesTest(unittest.TestCase):
    def read(self, body, ext=".bms", **header):
        data = bms(notes=body, **header)
        return read_notes(data, ext, parse_chart(data, ext)[0]["keys"])

    def test_lanes(self):
        cases = ((5, ".bms", "16 11 12 13 14 15"), (7, ".bme", "16 11 12 13 14 15 18 19"),
                 (9, ".pms", "11 12 13 14 15 22 23 24 25"),
                 (10, ".bms", "16 11 12 13 14 15 21 22 23 24 25 26"),
                 (14, ".bme", "16 11 12 13 14 15 18 19 21 22 23 24 25 28 29 26"))
        for keys, ext, channels in cases:
            channels = channels.split()
            notes, issues = self.read("\n".join(f"#{i:03d}{c}:01" for i, c in enumerate(channels)), ext)
            self.assertEqual(unpack(notes["taps"]), [(i, i, 0) for i in range(len(channels))], keys)
            self.assertEqual((notes["notes"], issues), (len(channels), []))

    def test_exact_places(self):
        notes, _ = self.read("#00111:0100000000000001\n#00112:010101\n#00113:" + "00" * 191 + "01\n#00118:01")
        self.assertEqual(unpack(notes["taps"]),
                         [(1, 1, 0), (1, 1, Fraction(7, 8)), (2, 1, 0), (2, 1, Fraction(1, 3)),
                          (2, 1, Fraction(2, 3)), (3, 1, Fraction(191, 192)), (6, 1, 0)])

    def test_long_notes(self):
        notes, issues = self.read("#00151:01000001\n#00251:0100\n#00351:0100\n#00118:01")
        self.assertEqual(unpack(notes["holds"]), [(1, 1, 0), (1, 1, Fraction(3, 4)), (1, 2, 0), (1, 3, 0)])
        self.assertEqual((notes["notes"], len(notes["taps"]), issues), (3, 4, []))
        notes, issues = self.read("#00151:010001\n#00118:01")
        self.assertEqual((notes["notes"], issues), (2, []))
        notes, issues = self.read("#00151:010101\n#00118:01")
        self.assertEqual((notes["notes"], issues[0][:2]), (2, ("notes", "notes")))

    def test_lnobj(self):
        notes, issues = self.read("#00111:01ZZ0102\n#00211:zz\n#00118:01", extra="#LNOBJ ZZ")
        self.assertEqual(unpack(notes["holds"]), [(1, 1, 0), (1, 1, Fraction(1, 4)),
                                                  (1, 1, Fraction(3, 4)), (1, 2, 0)])
        self.assertEqual(unpack(notes["taps"]), [(1, 1, Fraction(1, 2)), (6, 1, 0)])
        self.assertEqual((notes["notes"], issues), (4, []))
        self.assertTrue(self.read("#00111:ZZ01\n#00118:01", extra="#LNOBJ ZZ")[1])

    def test_overlapping_long_notes_are_reviewed(self):
        notes, issues = self.read("#00151:01000001\n#00111:000100ZZ\n#00118:01", extra="#LNOBJ ZZ")
        self.assertIsNone(notes)
        self.assertIn("overlap", issues[0][2])

    def test_tempo_and_stops(self):
        extra = "#BPM01 75.5\n#STOP01 96\n#00102:0.75"
        notes, issues = self.read("#00118:01\n#00103:00B4\n#00108:00000001\n#00109:0001\n#00211:01", extra=extra)
        self.assertEqual((notes["bpm"], notes["changes"]), (150, [[1, "1/2", 180], [1, "3/4", 75.5]]))
        self.assertEqual((notes["stops"], notes["beats"], issues), ([[1, "1/2", 96]], [[1, 3], [2, 4]], []))
        notes, issues = self.read("#00118:01\n#00109:02")
        self.assertNotIn("stops", notes)
        self.assertEqual(issues[0][:2], ("notes", "notes"))
        self.assertIsNone(self.read("#00118:01", bpm=None)[0])
        self.assertEqual(self.read("#00003:B4\n#00118:01", bpm=None)[0]["bpm"], 180)

    def test_random_uses_first_branch(self):
        body = ("#RANDOM 2\n#IF 1\n#00111:01\n#ELSE\n#00112:0101\n#ENDIF\n#ENDRANDOM\n"
                "#SETRANDOM 3\n#IF 1\n#00113:01\n#ELSEIF 3\n#00114:01\n#ENDIF\n#00118:01")
        notes, _ = self.read(body)
        self.assertEqual([lane for lane, *_ in unpack(notes["taps"])], [1, 4, 6])
        self.assertIsNone(self.read("#SWITCH 2\n#CASE 1\n#00111:01\n#SKIP\n#ENDSW\n#00118:01")[0])

    def test_unreadable(self):
        for body, ext, extra in (("", ".bms", ""), ("#00111:01\n#00116:01", ".pms", ""),
                                 ("#00118:01", ".bms", "#00102:x"), ("#00118:01", ".bms", "#00102:0"),
                                 ("#00118:01", ".bms", "#LNTYPE 2")):
            notes, issues = self.read(body, ext, extra=extra)
            self.assertIsNone(notes, body)
            self.assertEqual(issues[-1][0], "notes")

    def test_bmson(self):
        root = {"info": {"init_bpm": 120, "resolution": 240, "mode_hint": "beat-7k"},
                "lines": [{"y": 0}, {"y": 960}, {"y": 1680}],
                "bpm_events": [{"y": 480, "bpm": 90}], "stop_events": [{"y": 960, "duration": 240}],
                "sound_channels": [{"notes": [{"x": 0, "y": 5}, {"x": 8, "y": 0}, {"x": 1, "y": 240, "l": 960},
                                              {"x": 1, "y": 1200, "l": 240}]}, {"notes": [{"x": 8, "y": 0}]}]}
        notes, issues = read_notes(json.dumps(root).encode(), ".bmson", 7)
        self.assertEqual((notes["notes"], unpack(notes["taps"]), issues), (3, [(0, 0, 0)], []))
        third = Fraction(1, 3)
        self.assertEqual(unpack(notes["holds"]), [(1, 0, Fraction(1, 4)), (1, 1, third), (1, 1, third),
                                                  (1, 1, 2 * third)])
        self.assertEqual((notes["beats"], notes["changes"], notes["stops"]),
                         ([[1, 3]], [[0, "1/2", 90]], [[1, 0, 48]]))
        root["sound_channels"][0]["notes"][1]["x"] = 12
        self.assertIsNone(read_notes(json.dumps(root).encode(), ".bmson", 7)[0])

    def test_size(self):
        pick = random.Random(1)
        rows = [[["01" if pick.random() < .2 else "00" for _ in range(16)] for _ in range(8)] for _ in range(75)]
        body = "\n".join(f"#{m:03d}{c}:{''.join(lane)}" for m, lanes in enumerate(rows)
                         for c, lane in zip("16 11 12 13 14 15 18 19".split(), lanes))
        notes, _ = self.read(body)
        self.assertGreater(notes["notes"], 1800)
        self.assertLess(len(json.dumps(notes, separators=(",", ":"))), 10_000)


class ChartFileTest(ToolTest):
    def setUp(self):
        super().setUp()
        for name, data in (("a.bms", bms()), ("b.bms", bms(notes="#00118:01", extra="#LNTYPE 2"))):
            folder = self.event / "Song"
            folder.mkdir(exist_ok=True)
            (folder / name).write_bytes(data)
        self.charts = self.root / "charts"

    def test_scan_writes_and_removes_chart_files(self):
        song = self.scan()[0]
        saved = json.loads((self.charts / f"{song['id']}.json").read_text("utf-8"))
        self.assertEqual([c["notes"] for c in song["charts"]], [2, None])
        self.assertEqual([c["notes"] for c in saved["charts"]], [2, None])
        self.assertEqual((saved["title"], saved["sample"]), ("テスト曲", False))
        self.assertEqual(saved["events"], song["events"])
        self.assertIn(("notes", "b.bms"), {(r["code"], r["file"]) for r in self.review()})
        for path in (self.event / "Song").iterdir():
            path.unlink()
        (self.event / "Song" / "c.bms").write_bytes(bms(title="Other"))
        new = self.scan()[0]
        self.assertEqual([p.stem for p in self.charts.iterdir()], [new["id"]])

    def test_shift_jis_names(self):
        sjis_zip(self.event / "p.zip", {"曲/譜面.bme": bms(title="別の曲", notes="#00111:01\n#00118:01\n#00119:01")})
        song = next(s for s in self.scan() if s["title"] == "別の曲")
        self.assertEqual([(c["file"], c["notes"]) for c in song["charts"]], [("譜面.bme", 3)])
        self.assertTrue((self.charts / f"{song['id']}.json").exists())

    def test_owner_can_hide_the_chart_page(self):
        song = self.scan()[0]
        self.override(song["id"], chart_view=False)
        self.scan()
        self.assertEqual(list(self.charts.iterdir()), [])

    def test_scan_drops_samples_and_keeps_real_songs(self):
        real = {**self.scan()[0], "id": "0123456789abcdef", "events": []}
        library = {"version": 1, "sample": True, "songs": [real, {**real, "id": "sample-01"}]}
        (self.root / "library.json").write_text(json.dumps(library), "utf-8")
        ids = {song["id"] for song in self.scan()}
        self.assertIn(real["id"], ids)
        self.assertNotIn("sample-01", ids)

    def test_takedown_removes_chart_file_for_good(self):
        song = self.scan()[0]
        self.assertEqual(self.run_tool(takedown, song["id"]), 0)
        self.assertEqual(list(self.charts.iterdir()), [])
        self.assertEqual({c["notes"] for c in self.songs()[0]["charts"]}, {None})
        self.assertEqual({c["notes"] for c in self.scan()[0]["charts"]}, {None})
        self.assertEqual(list(self.charts.iterdir()), [])


class LuminariaTest(ToolTest):
    """The standard check for chart features, with the owner's copy of the song in work/ref/."""

    def setUp(self):
        super().setUp()
        package = next(REFERENCE.glob("*Luminaria*.zip"), None) if REFERENCE.is_dir() else None
        if not package:
            self.skipTest("no Luminaria package in work/ref/")
        with zipfile.ZipFile(package) as source:
            folder = self.event / "Luminaria"
            folder.mkdir()
            for name in source.namelist():
                if Path(name).suffix.lower() in CHART_EXTS:
                    (folder / Path(name).name).write_bytes(source.read(name))

    def test_known_figures(self):
        song = self.scan()[0]
        self.assertEqual(self.review(), [])
        self.assertEqual((song["bpmMin"], song["bpmMax"]), (197, 227))
        saved = json.loads((self.root / "charts" / f"{song['id']}.json").read_text("utf-8"))
        charts = {chart["difficulty"]: chart for chart in saved["charts"]}
        self.assertEqual((charts[3]["notes"], charts[4]["notes"]), (1272, 1870))
        for chart in charts.values():
            self.assertEqual(len(unpack(chart["taps"])), chart["notes"])
        self.assertLess(len(json.dumps(charts[4], separators=(",", ":"))), 10_000)


del ToolTest  # its own tests run in test_tools.py

if __name__ == "__main__":
    unittest.main()
