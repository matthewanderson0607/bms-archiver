"""Read the notes and timing of a chart for the chart page.

A position is a measure number and an exact fraction of that measure. In the saved
data each measure is one string of "lane:division:places", separated by spaces.
Places are base-36 numbers, all as wide as the largest place needs, so "1:16:048c"
is lane 1 on the four beats of a 4/4 measure. Long notes use the same form; in each
lane they alternate between a start and an end.
"""
import json
import math
import re
from collections import defaultdict
from fractions import Fraction

from bms_parser import MAX_CHART_BYTES, _pairs, number, split_lines

# Lanes from left to right, as BMS channels. bmson numbers the same lanes differently.
LAYOUTS = {
    5: "16 11 12 13 14 15",
    7: "16 11 12 13 14 15 18 19",
    9: "11 12 13 14 15 22 23 24 25",
    10: "16 11 12 13 14 15 21 22 23 24 25 26",
    14: "16 11 12 13 14 15 18 19 21 22 23 24 25 28 29 26",
}
BMSON_LAYOUTS = {
    5: [8, 1, 2, 3, 4, 5],
    7: [8, 1, 2, 3, 4, 5, 6, 7],
    9: list(range(1, 10)),
    10: [8, 1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 16],
    14: [8, *range(1, 8), *range(9, 16), 16],
    24: [25, 26, *range(1, 25)],  # the two wheel directions, then the keys
}
MAX_MEASURES = 5000
FREE_ZONE = ("17", "27")  # not judged as notes
_LINE = re.compile(rb"#(\d{3})([0-9A-Za-z]{2}):\s*(\S*)")
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


class Unreadable(Exception):
    """The notes cannot be shown without guessing."""


def _first_branch(lines):
    """Yield the lines of a chart with every #RANDOM set to 1, so results never vary."""
    values, active = [], []  # active: [this branch is used, one was used already]
    for line in lines:
        words = line.split(None, 1)
        command = words[0].upper() if words else b""
        argument = words[1].strip() if len(words) > 1 else b""
        if command == b"#SWITCH" or command == b"#SETSWITCH":
            raise Unreadable("#SWITCH is not supported")
        if command in (b"#RANDOM", b"#SETRANDOM", b"#IF", b"#ELSEIF") and not argument.isdigit():
            raise Unreadable(f"{command.decode('ascii', 'replace')} without a number")
        if command == b"#RANDOM":
            values.append(1)
        elif command == b"#SETRANDOM":
            values.append(int(argument[:9]))
        elif command == b"#ENDRANDOM":
            del values[-1:]
        elif command == b"#IF":
            hit = bool(values) and values[-1] == int(argument[:9])
            active.append([hit, hit])
        elif command == b"#ELSEIF" and active:
            hit = not active[-1][1] and bool(values) and values[-1] == int(argument[:9])
            active[-1] = [hit, active[-1][1] or hit]
        elif command == b"#ELSE" and active:
            active[-1] = [not active[-1][1], True]
        elif command in (b"#ENDIF", b"#END") and active:
            active.pop()
        elif all(used for used, _ in active):
            yield line


def _read_bms(data, keys, issues):
    lengths, objects, headers = {}, defaultdict(list), {}
    for line in _first_branch(split_lines(data)[0]):
        found = _LINE.match(line)
        if found:
            measure, channel, body = int(found[1]), found[2].decode().upper(), found[3]
            if channel == "02":
                if not re.fullmatch(rb"\d{0,6}(\.\d{0,20})?", body) or not re.search(rb"[1-9]", body):
                    raise Unreadable(f"measure {measure:03d} has an unusable length")
                lengths[measure] = Fraction(body.decode()) * 4
            elif channel in ("03", "08", "09") or channel[0] in "1256":
                pairs = _pairs(re.match(rb"[0-9A-Za-z]*", body)[0].decode())
                objects[channel] += [((measure, Fraction(i, len(pairs))), value)
                                     for i, value in enumerate(pairs) if value != "00"]
            continue
        words = line[1:].split(None, 1)
        if line.startswith(b"#") and words:
            headers[words[0].decode("ascii", "replace")] = (
                words[1].strip().decode("ascii", "replace") if len(words) > 1 else "")

    plain = {name.upper(): value for name, value in headers.items()}
    # Base-62 IDs are case-sensitive, base-36 IDs are not.
    fold = str if plain.get("BASE") == "62" else str.upper
    table = {}
    for name, value in headers.items():
        kind = re.fullmatch(r"(?:EX)?(BPM|STOP)(..)", name, re.IGNORECASE)
        if kind:
            table[kind[1].upper(), fold(kind[2])] = number(value)
    if plain.get("LNTYPE", "1") not in ("1", ""):
        raise Unreadable(f"#LNTYPE {plain['LNTYPE']} is not supported")

    layout = LAYOUTS[keys].split()
    taps, holds, unpaired = [], [], 0
    end = fold(plain.get("LNOBJ", ""))
    tapped = defaultdict(dict)  # a later object replaces one at the same place
    for channel in sorted(c for c in objects if objects[c]):
        lane = {"1": "1", "5": "1", "2": "2", "6": "2"}.get(channel[0], "") + channel[1]
        if channel[0] == "0" or lane in FREE_ZONE and keys != 9:
            continue
        if lane not in layout:
            raise Unreadable(f"notes in channel {channel} do not fit {keys} keys")
        index = layout.index(lane)
        if channel[0] in "12":
            tapped[index].update(objects[channel])
        else:
            places = sorted(dict(objects[channel]))
            unpaired += len(places) % 2
            holds += [(index, a, b) for a, b in zip(places[::2], places[1::2])]
    for index, found in tapped.items():
        previous = None
        for place, value in sorted(found.items()):
            if end and fold(value) == end:
                if previous is None:
                    unpaired += 1
                else:
                    holds.append((index, previous, place))
                previous = None
                continue
            if previous is not None:
                taps.append((index, previous))
            previous = place
        if previous is not None:
            taps.append((index, previous))
    if unpaired:
        issues.append(("notes", "notes", f"{unpaired} long notes without a start or end were ignored"))

    # Undefined BPM changes are already reported with the BPM range.
    tempo = [(place, int(v, 16)) for place, v in objects["03"] if re.fullmatch("[0-9A-Fa-f]{2}", v)]
    tempo += [(place, table.get(("BPM", fold(v)))) for place, v in objects["08"]]
    stops = [(place, table.get(("STOP", fold(v)))) for place, v in objects["09"]]
    return taps, holds, lengths, number(plain.get("BPM", "")), tempo, stops


def _read_bmson(data, keys, issues):
    root = json.loads(data.decode("utf-8-sig"))
    info = root["info"]
    if info.get("mode_hint") == "popn-5k":
        raise Unreadable("popn-5k is not supported")
    whole = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 1 << 40
    rows = lambda parent, name: [x for x in parent.get(name) or [] if isinstance(x, dict)]
    resolution = info.get("resolution", 240)
    if not whole(resolution) or not resolution:
        raise Unreadable(f"unusable info.resolution {resolution!r}")
    layout, found = BMSON_LAYOUTS[keys], {}
    for sound in rows(root, "sound_channels"):
        for note in rows(sound, "notes"):
            lane, pulse, length = note.get("x"), note.get("y"), note.get("l") or 0
            if not lane:
                continue  # background sound
            if lane not in layout or not whole(pulse) or not whole(length):
                raise Unreadable(f"a note in lane {lane!r} does not fit {keys} keys")
            place = (layout.index(lane), pulse)  # layered sounds share one note
            found[place] = max(length, found.get(place, 0))
    last = max([pulse + length for (_, pulse), length in found.items()], default=0)

    starts = sorted({0, *(x["y"] for x in rows(root, "lines") if whole(x.get("y")))})
    while starts[-1] <= last and len(starts) <= MAX_MEASURES:
        starts.append(starts[-1] + 4 * resolution)
    if len(starts) > MAX_MEASURES:
        raise Unreadable("too many measures")
    lengths = {i: Fraction(b - a, resolution) for i, (a, b) in enumerate(zip(starts, starts[1:]))}

    def place(pulse):
        low, high = 0, len(starts) - 1
        while high - low > 1:
            middle = (low + high) // 2
            low, high = (middle, high) if starts[middle] <= pulse else (low, middle)
        return low, Fraction(pulse - starts[low], starts[low + 1] - starts[low])

    def events(name, field):
        out = []
        for x in rows(root, name):
            value = x.get(field)
            valid = isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e12
            if not whole(x.get("y")) or not valid:
                raise Unreadable(f"unusable entry in {name}")
            if x["y"] < starts[-1]:
                out.append((place(x["y"]), number(format(value, "f"))))
        return out

    taps = [(lane, place(p)) for (lane, p), length in found.items() if not length]
    holds = [(lane, place(p), place(p + length)) for (lane, p), length in found.items() if length]
    base = info.get("init_bpm")
    usable = isinstance(base, (int, float)) and not isinstance(base, bool) and abs(base) < 1e12
    base = number(format(base, "f")) if usable else None
    stops = [(where, value * 48 / resolution) for where, value in events("stop_events", "duration")]
    return taps, holds, lengths, base, events("bpm_events", "bpm"), stops


def _base36(value, width):
    text = ""
    while value or len(text) < width:
        value, digit = divmod(value, 36)
        text = _DIGITS[digit] + text
    return text


def _pack(events, measures):
    """Group (lane, place) events by measure and lane."""
    groups = [defaultdict(list) for _ in range(measures)]
    for lane, (measure, part) in sorted(events):
        groups[measure][lane].append(part)
    out = []
    for lanes in groups:
        words = []
        for lane, parts in sorted(lanes.items()):
            division = math.lcm(*(p.denominator for p in parts))
            width = len(_base36(division - 1, 1))
            places = "".join(_base36(int(p * division), width) for p in parts)
            words.append(f"{lane}:{division}:{places}")
        out.append(" ".join(words))
    return out


def _short(value):
    """A fraction as JSON: a whole number, or text such as "3/4"."""
    return int(value) if value == int(value) else str(Fraction(value))


def read_notes(data, ext, keys):
    """Return (notes for the chart page or None, [(code, field, detail)])."""
    issues = []
    try:
        if len(data) > MAX_CHART_BYTES:
            raise Unreadable("chart file is too large")
        bmson = ext.lower() == ".bmson"
        if keys not in (BMSON_LAYOUTS if bmson else LAYOUTS):
            raise Unreadable("unknown number of keys" if keys is None else f"{keys} keys are not supported")
        taps, holds, lengths, base, tempo, stops = (_read_bmson if bmson else _read_bms)(data, keys, issues)
        if not taps and not holds:
            raise Unreadable("no playable notes")
        ends = {}
        for lane, start, end in sorted(holds):
            if start < ends.get(lane, start):
                raise Unreadable("long notes overlap")
            ends[lane] = end
        measures = max([p[0] for _, p in taps] + [end[0] for *_, end in holds]) + 1

        if any(value is None or value < 0 for _, value in stops):
            issues.append(("notes", "notes", "undefined or negative STOPs were ignored"))
        changes, bpm = [], base if base and base > 0 else None
        for place, value in sorted((p, v) for p, v in tempo if v and v > 0):
            if bpm is None and place != (0, 0):
                break
            if value != bpm and place[0] < measures:
                if bpm is not None:
                    changes.append([place[0], _short(place[1]), value])
                else:
                    base = value
                bpm = value
        if bpm is None:
            raise Unreadable("no usable initial BPM")

        notes = {"notes": len(taps) + len(holds), "bpm": base, "taps": _pack(taps, measures)}
        if holds:
            notes["holds"] = _pack([(lane, p) for lane, *both in holds for p in both], measures)
        beats, length = [], 4  # [first measure, beats per measure], until the next entry
        for measure in range(measures):
            if lengths.get(measure, 4) != length:
                length = lengths.get(measure, 4)
                beats.append([measure, _short(length)])
        stops = [[p[0], _short(p[1]), round(v, 3)] for p, v in sorted((p, v) for p, v in stops if v and v > 0)
                 if p[0] < measures]
        notes.update({k: v for k, v in (("beats", beats), ("changes", changes), ("stops", stops)) if v})
        return notes, issues
    except (Unreadable, UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError,
            RecursionError) as error:
        return None, issues + [("notes", "notes", f"no chart page: {error}")]
