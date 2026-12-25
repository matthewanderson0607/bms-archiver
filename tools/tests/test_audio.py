import importlib.util
import io
import json
import shutil
import sys
import unittest
import wave
import zipfile
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_audio
import takedown
from test_notes import REFERENCE
from test_tools import ToolTest, bms

CAN_MIX = bool(shutil.which("ffmpeg") and importlib.util.find_spec("numpy"))


def tone(seconds, level=8000):
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setparams((1, 2, 44100, 0, "NONE", ""))
        samples = array("h", [level if i // 50 % 2 else -level for i in range(int(seconds * 44100))])
        sound.writeframes(samples.tobytes())
    return out.getvalue()


class SoundsTest(unittest.TestCase):
    def heard(self, body, extra="", **header):
        extra = "#WAV01 a.wav\n#WAV02 b.wav\n#WAV0Z c.wav\n" + extra
        return render_audio.read_sounds(bms(notes=body, extra=extra, bpm="120", **header))

    def test_background_and_notes(self):
        sounds = self.heard("#00101:01\n#00101:0002\n#00111:0002\n#00131:01\n#00118:03")
        self.assertEqual(sounds, [(2, b"a.wav"), (3, b"b.wav"), (3, b"b.wav")])

    def test_long_notes_sound_once(self):
        self.assertEqual(self.heard("#00151:01000001"), [(2, b"a.wav")])
        self.assertEqual(self.heard("#00111:01000Z00", "#LNOBJ 0Z"), [(2, b"a.wav")])

    def test_tempo_and_stop(self):
        body = "#00102:0.5\n#00108:01\n#00109:0001\n#00111:0101\n#00211:01"
        sounds = self.heard(body, "#BPM01 60\n#STOP01 48")
        self.assertEqual([seconds for seconds, _ in sounds], [2, 3, 5])

    def test_base_62(self):
        sounds = self.heard("#00101:aAAa", "#BASE 62\n#WAVaA x.wav\n#WAVAa y.wav")
        self.assertEqual([name for _, name in sounds], [b"x.wav", b"y.wav"])

    def test_sound_names(self):
        files = {"snd/a.ogg": 1, "曲.wav": 2}
        self.assertEqual(render_audio.find_sound(b"SND\\A.wav", files), 1)
        self.assertEqual(render_audio.find_sound("曲.wav".encode("cp932"), files), 2)
        self.assertIsNone(render_audio.find_sound(b"../../etc/passwd", files))


@unittest.skipUnless(CAN_MIX, "needs ffmpeg and numpy")
class RenderTest(ToolTest):
    def setUp(self):
        super().setUp()
        folder = self.event / "Song"
        folder.mkdir()
        head = "#WAV01 a.wav\n#WAV02 b.wav"
        (folder / "a.bms").write_bytes(bms(bpm="120", extra=head, notes="#00101:0101\n#00118:02"))
        (folder / "b.bms").write_bytes(bms(bpm="60", extra=head, notes="#00101:0101\n#00118:02"))
        (folder / "a.wav").write_bytes(tone(.5))
        (folder / "b.wav").write_bytes(tone(.2))
        self.song = self.scan()[0]
        self.audio = self.root / "audio" / f"{self.song['id']}.mp3"

    def charts(self):
        return json.loads((self.root / "charts" / f"{self.song['id']}.json").read_text("utf-8"))["charts"]

    def test_skipped_when_disabled(self):
        self.override(self.song["id"], audio_ok=False)
        self.assertEqual(self.run_tool(render_audio), 0)
        self.assertFalse(self.audio.exists())
        with self.assertRaises(SystemExit):
            self.run_tool(render_audio, self.song["id"])

    def test_render_scan_and_takedown(self):
        self.override(self.song["id"], audio_credit="Somebody")
        self.assertEqual(self.run_tool(render_audio), 0)
        self.assertGreater(self.audio.stat().st_size, 10_000)
        self.assertEqual([c.get("audio") for c in self.charts()], [3.5, None])  # the other has another tempo
        before = (self.root / "charts" / f"{self.song['id']}.json").read_text("utf-8")
        self.scan()
        self.assertEqual((self.root / "charts" / f"{self.song['id']}.json").read_text("utf-8"), before)
        self.assertIn('"credit":"Somebody"', before)
        self.assertEqual(self.run_tool(takedown, self.song["id"]), 0)
        self.assertFalse(self.audio.exists())
        self.scan()
        self.assertFalse(self.audio.exists())
        self.assertEqual(self.run_tool(render_audio), 0)
        self.assertFalse(self.audio.exists())

    def test_default_render_and_disable(self):
        self.assertEqual(self.run_tool(render_audio), 0)
        self.assertTrue(self.audio.exists())
        self.override(self.song["id"], audio_ok=False)
        self.scan()
        self.assertFalse(self.audio.exists())
        self.assertEqual([c.get("audio") for c in self.charts()], [None, None])


class LuminariaAudioTest(unittest.TestCase):
    @unittest.skipUnless(CAN_MIX, "needs ffmpeg and numpy")
    def test_length(self):
        package = next(REFERENCE.glob("*Luminaria*.zip"), None) if REFERENCE.is_dir() else None
        if not package:
            self.skipTest("no Luminaria package in work/ref/")
        import tempfile
        with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(package) as source:
            files = {}
            for i, name in enumerate(source.namelist()):
                if name.lower().endswith((".ogg", "another7.bme")):
                    path = Path(folder, f"{i}{Path(name).suffix}")
                    path.write_bytes(source.read(name))
                    files[Path(name).name.lower()] = path
            chart = next(path for name, path in files.items() if name.endswith(".bme"))
            samples, missing = render_audio.mix(render_audio.read_sounds(chart.read_bytes()), files)
        self.assertEqual(missing, [])
        self.assertAlmostEqual(len(samples) / render_audio.RATE, 148, delta=1)


del ToolTest  # its own tests run in test_tools.py

if __name__ == "__main__":
    unittest.main()
