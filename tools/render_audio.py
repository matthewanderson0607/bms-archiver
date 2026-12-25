#!/usr/bin/env python3
"""Mix the sounds of scanned songs into one music file each, for the Live view.

Only for songs with "audio_ok": true in data/overrides.json, because the music becomes
public with the website. Writes data/audio/SONG_ID.mp3 and notes in data/charts/ which
charts it fits. Needs ffmpeg and numpy. Run the same command again if it is interrupted.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import library as lib
from bms_notes import _LINE, Unreadable, _first_branch
from bms_parser import CHART_EXTS, MAX_CHART_BYTES, _pairs, number, split_lines

RATE = 44100
MAX_SECONDS = 20 * 60
SOUND_EXTS = (".wav", ".ogg", ".flac", ".mp3")
SAME = 0.9  # share of equal sounds needed to use one mix for another chart
# Sounds come from untrusted packages: ffmpeg may read its input and nothing else.
DECODE = ["ffmpeg", "-v", "error", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-map", "0:a:0",
          "-t", str(MAX_SECONDS), "-f", "f32le", "-ac", "2", "-ar", str(RATE), "pipe:1"]


def read_sounds(data):
    """Return [(seconds, file name)] for everything heard when a BMS chart is played."""
    lengths, objects, headers = {}, defaultdict(list), {}
    for line in _first_branch(split_lines(data)[0]):
        found = _LINE.match(line)
        if found:
            measure, channel, body = int(found[1]), found[2].decode().upper(), found[3]
            if channel == "02":
                lengths[measure] = Fraction(body.decode()) * 4
            elif channel in ("01", "03", "08", "09") or channel[0] in "1256":
                pairs = _pairs(re.match(rb"[0-9A-Za-z]*", body)[0].decode())
                objects[channel] += [(measure, Fraction(i, len(pairs)), value)
                                     for i, value in enumerate(pairs) if value != "00"]
            continue
        words = line[1:].split(None, 1)
        if line.startswith(b"#") and len(words) > 1:
            headers[words[0].decode("ascii", "replace")] = words[1].strip()

    plain = {name.upper(): value for name, value in headers.items()}
    fold = str if plain.get("BASE") == b"62" else str.upper
    table = {}
    for name, value in headers.items():
        kind = re.fullmatch(r"(?:EX)?(BPM|STOP|WAV)(..)", name, re.IGNORECASE)
        if kind:
            table[kind[1].upper(), fold(kind[2])] = value
    value_of = lambda kind, key: number(table.get((kind, fold(key)), b"").decode("ascii", "replace"))

    starts, beat = [], Fraction(0)
    for measure in range(max((m for found in objects.values() for m, *_ in found), default=0) + 1):
        starts.append(beat)
        beat += lengths.get(measure, 4)
    at = lambda measure, part: starts[measure] + lengths.get(measure, 4) * part

    # Order at one place: sounds are heard first, then the BPM changes, then the chart stops.
    end = fold(plain.get("LNOBJ", b"").decode("ascii", "replace"))
    events = []
    for channel, found in objects.items():
        places = [(at(m, part), value) for m, part, value in found]
        if channel in ("03", "08", "09"):
            for place, value in places:
                if channel == "03":
                    value = int(value, 16) if re.fullmatch("[0-9A-Fa-f]{2}", value) else None
                else:
                    value = value_of("BPM" if channel == "08" else "STOP", value)
                if value and value > 0:
                    events.append((place, 2 if channel == "09" else 1, value))
            continue
        if channel[0] in "56":  # a long note is heard at its start
            places = sorted(dict(places).items())[::2]
        elif channel != "01":
            places = [(place, value) for place, value in dict(places).items() if fold(value) != end]
        events += [(place, 0, fold(value)) for place, value in places]

    bpm = number(plain.get("BPM", b"").decode("ascii", "replace"))
    sounds, seconds, last = [], 0.0, Fraction(0)
    for place, kind, value in sorted(events):
        if place > last:
            if not bpm or bpm <= 0:
                raise Unreadable("no usable initial BPM")
            seconds, last = seconds + float(place - last) * 60 / bpm, place
        if kind == 0:
            name = table.get(("WAV", value))
            if name:
                sounds.append((seconds, name))
        elif kind == 1:
            bpm = value
        elif bpm:
            seconds += value / 48 * 60 / bpm
    return sounds


def find_files(folder):
    """Return {lower-case path inside the folder: path}, without links."""
    found = {}
    for parent, _, names in os.walk(folder):
        for name in names:
            path = Path(parent, name)
            if not path.is_symlink():
                found[path.relative_to(folder).as_posix().lower()] = path
    return found


def find_sound(name, files):
    """Match a sound named in a chart; charts often say .wav when the file is .ogg."""
    for encoding in ("cp932", "utf-8", "cp949"):
        try:
            key = name.decode(encoding).replace("\\", "/").lower()
        except UnicodeDecodeError:
            continue
        stem = os.path.splitext(key)[0]
        for candidate in (key, *(stem + ext for ext in SOUND_EXTS)):
            if candidate in files:
                return files[candidate]
    return None


def mix(sounds, files):
    """Return (stereo samples starting at the start of the chart, [missing sounds])."""
    import numpy as np

    times, missing = defaultdict(set), set()
    for seconds, name in sounds:
        path = find_sound(name, files)
        if path:
            times[path].add(round(seconds * RATE))
        else:
            missing.add(name.decode("cp932", "replace"))

    def load(path):
        result = subprocess.run(DECODE, input=path.read_bytes(), capture_output=True)
        return path, np.frombuffer(result.stdout[:len(result.stdout) // 8 * 8], np.float32).reshape(-1, 2)

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        loaded = list(pool.map(load, times))
    missing |= {path.name for path, sound in loaded if not len(sound)}
    loaded = [(path, sound) for path, sound in loaded if len(sound)]
    if not loaded:
        raise Unreadable("none of its sounds can be read")
    total = max(max(times[path]) + len(sound) for path, sound in loaded)
    if total > MAX_SECONDS * RATE:
        raise Unreadable("the music is too long")
    out = np.zeros((total, 2), np.float32)
    fade = np.linspace(1, 0, 220, dtype=np.float32)[:, None]
    for path, sound in loaded:
        starts = sorted(times[path])
        for start, following in zip(starts, starts[1:] + [total]):
            # Playing a sound again cuts off its previous one, with a short fade.
            part = sound[:following - start]
            if 220 < len(part) < len(sound):
                part = part.copy()
                part[-220:] *= fade
            out[start:start + len(part)] += part
    level = np.abs(out).max(1)
    if not level.max():
        raise Unreadable("the music is silent")
    end = np.flatnonzero(level > level.max() / 1000)[-1] + RATE // 2  # without the silent tail
    return out[:end], sorted(missing)


def encode(samples, target):
    """Save as MP3 at an even loudness. The start stays in place, so it matches the chart."""
    data = samples.tobytes()
    source = ["ffmpeg", "-nostats", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "pipe:0"]
    report = subprocess.run([*source, "-af", "ebur128", "-f", "null", "-"], input=data,
                            capture_output=True, check=True).stderr.decode("utf-8", "replace")
    loudness = re.findall(r"I:\s+(-?[\d.]+) LUFS", report)
    gain = -14 - float(loudness[-1]) if loudness and float(loudness[-1]) > -60 else 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".tmp-") as folder:
        part = Path(folder, "audio.mp3")
        subprocess.run([*source, "-v", "error", "-af",
                        f"volume={gain:.2f}dB,alimiter=limit=0.89:level=0:attack=2:release=60:latency=1",
                        "-c:a", "libmp3lame", "-b:a", "160k", "-map_metadata", "-1", str(part)],
                       input=data, check=True)
        os.replace(part, target)


def render(song, folder, target):
    """Mix one song. Return (seconds, [does the mix fit this chart], [missing sounds])."""
    heard = []
    for chart in song["charts"]:
        path = Path(folder, chart["file"])
        sounds = []
        if path.suffix.lower() in CHART_EXTS and path.suffix.lower() != ".bmson" and not path.is_symlink():
            data = path.read_bytes()
            if len(data) <= MAX_CHART_BYTES:
                try:
                    sounds = read_sounds(data)
                except (Unreadable, ValueError, IndexError):
                    pass  # this chart gets no music
        heard.append(sounds)
    counts = [Counter((round(seconds, 2), name) for seconds, name in sounds) for sounds in heard]
    main = max(range(len(heard)), key=lambda i: len(heard[i]))
    if not heard[main]:
        raise Unreadable("no chart with sounds (bmson is not supported)")
    fits = [bool(c) and sum((c & counts[main]).values()) >= SAME * max(c.total(), counts[main].total())
            for c in counts]
    samples, missing = mix(heard[main], find_files(folder))
    encode(samples, target)
    return len(samples) / RATE, fits, missing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="*", metavar="SONG_ID", help="only these songs (default: all allowed)")
    parser.add_argument("--redo", action="store_true", help="mix songs again that have music already")
    lib.add_common_arguments(parser)
    args = parser.parse_args(argv)
    try:
        import numpy  # noqa: F401
    except ImportError:
        parser.error("numpy is not installed: sudo apt install python3-numpy")
    if not shutil.which("ffmpeg"):
        parser.error("ffmpeg is not installed: sudo apt install ffmpeg")

    failed = 0
    with lib.lock(args.work):
        library, index = lib.load_library(args.library), lib.load_index(args.work)
        overrides = lib.load_overrides(args.overrides)
        songs = {s["id"]: s for s in library["songs"]}
        allowed = {i for i in songs if overrides.get(i, {}).get("audio_ok") is True}
        refused = [i for i in args.ids if i not in allowed]
        if refused:
            parser.error('unknown, or without "audio_ok": true in the overrides: ' + ", ".join(refused))
        for song_id in args.ids or sorted(allowed):
            song, target = songs[song_id], lib.audio_file(args.library, song_id)
            name = f"{song['title']} [{song_id}]"
            path = lib.chart_file(args.library, song_id)
            saved = json.loads(path.read_text("utf-8")) if path.exists() else None
            if not saved:
                print(f"{name}: has no chart page")
                continue
            if target.exists() and any(c.get("audio") for c in saved["charts"]) and not args.redo:
                print(f"{name}: done before")
                continue
            source = index.get(song_id, {}).get("source")
            if not source or not Path(source).is_dir():
                print(f"{name}: extracted songs not found; run tools/scan.py first")
                failed += 1
                continue
            try:
                seconds, fits, missing = render(song, Path(source), target)
            except (Unreadable, OSError, subprocess.CalledProcessError) as error:
                print(f"{name}: failed: {error}")
                failed += 1
                continue
            for chart, fit in zip(saved["charts"], fits):
                chart.pop("audio", None)
                if fit and chart["notes"]:
                    chart["audio"] = round(seconds, 2)
            lib.write_chart_file(path, {**saved, "credit": overrides[song_id].get("audio_credit")})
            print(f"{name}: {int(seconds // 60)}:{int(seconds % 60):02d}, {target.stat().st_size / 1e6:.1f} MB, "
                  f"fits {sum(fits)} of {len(fits)} charts"
                  + (f"; {len(missing)} sounds missing: " + ", ".join(missing[:5]) if missing else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
