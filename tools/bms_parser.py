"""Read metadata from BMS charts. Anything missing or unclear becomes None plus an issue."""
import json
import re

CHART_EXTS = {".bms", ".bme", ".bml", ".pms", ".bmson"}
TEXT_FIELDS = ("title", "subtitle", "artist", "genre")
MAX_CHART_BYTES = 100 * 1024 * 1024

DIFFICULTIES = ("beginner", "normal", "hyper", "another", "insane")  # #DIFFICULTY 1 to 5

_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)", re.ASCII)
_OBJECT_LINE = re.compile(rb"#(\d{3})([0-9A-Za-z]{2}):\s*([0-9A-Za-z]*)")
_HEADER_LINE = re.compile(rb"#([A-Za-z][0-9A-Za-z]*)(?:\s+(.*))?$", re.DOTALL)
_BMSON_MODES = {
    "beat-5k": 5, "beat-7k": 7, "beat-10k": 10, "beat-14k": 14,
    "popn-5k": 5, "popn-9k": 9, "keyboard-24k": 24, "keyboard-24k-double": 48,
}


def number(text):
    """Return an int or float for a plain decimal number, otherwise None."""
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        return None
    value = float(text)
    if value in (float("inf"), float("-inf")):
        return None
    return int(value) if value == int(value) else round(value, 3)


def decode_bytes(raw):
    """Decode text or a file name as ASCII, UTF-8 or Shift-JIS (cp932); None if neither fits.

    Short half-width kana can also be valid two-byte UTF-8, so UTF-8 is only
    preferred when every non-ASCII character takes three or more bytes, as
    Japanese and Korean text does.
    """
    try:
        text = raw.decode("utf-8")
        if all(ord(c) < 0x80 or ord(c) > 0x7FF for c in text):
            return text
    except UnicodeDecodeError:
        text = None
    try:
        return raw.decode("cp932")
    except UnicodeDecodeError:
        return text


def _as_korean(raw):
    """Return the EUC-KR reading if all non-ASCII characters are Hangul, otherwise None."""
    try:
        text = raw.decode("euc_kr")
    except UnicodeDecodeError:
        return None
    wide = [c for c in text if ord(c) > 0x7F]
    return text if wide and all("\uac00" <= c <= "\ud7a3" for c in wide) else None


def _header_text(name, raw, issues, is_utf8):
    """Decode one header value, reporting anything that would need a guess."""
    if is_utf8:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            issues.append(("encoding", name, "invalid UTF-8"))
            return None
    text = decode_bytes(raw)
    if text is None or text.encode("utf-8") != raw:
        korean = _as_korean(raw)
        if korean:
            issues.append(("encoding", name, f"Korean {korean!r} or Shift-JIS {text!r}?"))
            return None
    if text is None:
        issues.append(("encoding", name, f"not Shift-JIS or UTF-8: {raw[:80]!r}"))
    elif re.search("[\uff61-\uff9f]{2}", text):
        issues.append(("check_text", name, f"half-width kana, check the encoding: {text!r}"))
    return text


def _empty():
    return {"title": None, "subtitle": None, "artist": None, "genre": None,
            "bpmMin": None, "bpmMax": None, "keys": None, "level": None, "difficulty": None}


def _bpm_range(chart, base, changes, starts_with_change, issues):
    values = [v for v in changes if v > 0]
    if len(values) != len(changes):
        issues.append(("bpm", "bpm", "zero or negative BPM changes were ignored"))
    if base is None:
        return
    if base <= 0:
        issues.append(("bpm", "bpm", f"unusable initial BPM {base}"))
        return
    if not starts_with_change:
        values.append(base)
    if values:
        chart["bpmMin"], chart["bpmMax"] = min(values), max(values)


def _pairs(data):
    return [data[i:i + 2] for i in range(0, len(data) - 1, 2)]


def _bms_keys(lanes, ext, issues):
    if not lanes:
        issues.append(("missing", "keys", "no playable notes"))
        return None
    if ext == ".pms":
        return 9
    odd = sorted(lane for lane in lanes if lane[1] not in "123456789")
    if odd:
        issues.append(("keys", "keys", "non-standard channels " + " ".join(odd)))
        return None
    seven = any(lane[1] in "89" for lane in lanes)
    double = any(lane[0] == "2" for lane in lanes)
    return (14 if seven else 10) if double else (7 if seven else 5)


def split_lines(data):
    """Return the lines of a BMS file and whether it is marked as Unicode."""
    is_utf8 = data.startswith(b"\xef\xbb\xbf")
    if is_utf8:
        data = data[3:]
    elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        data, is_utf8 = data.decode("utf-16").encode("utf-8"), True
    return [line.strip() for line in re.split(rb"[\r\n]+", data)], is_utf8


def parse_bms(data, ext):
    chart, issues = _empty(), []
    lines, is_utf8 = split_lines(data)

    headers, conditional = {}, set()
    bpm_table, bpm_hex, bpm_ids = {}, [], []
    lanes, depth, starts_with_change = set(), 0, False
    for line in lines:
        obj = _OBJECT_LINE.match(line)
        if obj:
            measure, channel, body = obj.groups()
            channel = channel.decode().upper()
            if channel not in ("03", "08") and channel[0] not in "1256":
                continue
            objects = _pairs(body)
            used = [o for o in objects if o != b"00"]
            if not used:
                continue
            if channel in ("03", "08"):
                (bpm_hex if channel == "03" else bpm_ids).extend(used)
                if measure == b"000" and objects[0] != b"00" and not depth:
                    starts_with_change = True
            else:
                # 5x and 6x are the long-note versions of 1x and 2x.
                lanes.add({"1": "1", "5": "1", "2": "2", "6": "2"}[channel[0]] + channel[1])
            continue
        head = _HEADER_LINE.match(line)
        if not head:
            continue
        name, value = head.group(1).decode(), (head.group(2) or b"").strip()
        upper = name.upper()
        if upper in ("IF", "SWITCH"):
            depth += 1
        elif upper in ("ENDIF", "ENDSW"):
            depth = max(0, depth - 1)
        elif re.fullmatch(r"(EX)?BPM[0-9A-Z]{2}", upper):
            bpm_table[name[-2:]] = number(value.decode("ascii", "replace"))
        elif upper in ("TITLE", "SUBTITLE", "ARTIST", "GENRE", "BPM", "PLAYLEVEL", "DIFFICULTY", "BASE"):
            if depth:
                conditional.add(upper)
            else:
                headers[upper] = value

    for field in TEXT_FIELDS:
        raw = headers.get(field.upper())
        if raw:
            chart[field] = _header_text(field, raw, issues, is_utf8)
        elif field.upper() in conditional:
            issues.append(("missing", field, "only set inside a random block"))
        elif field != "subtitle":  # subtitles are optional
            issues.append(("missing", field, f"no #{field.upper()}"))

    def numeric(header, field):
        raw = headers.get(header, b"").decode("ascii", "replace")
        value = number(raw)
        if value is None:
            issues.append(("invalid" if raw else "missing", field, f"#{header} {raw!r}"))
        return value

    chart["level"] = numeric("PLAYLEVEL", "level")
    difficulty = numeric("DIFFICULTY", "difficulty")
    if difficulty in range(1, len(DIFFICULTIES) + 1):
        chart["difficulty"] = difficulty
    elif difficulty is not None:
        issues.append(("invalid", "difficulty", f"#DIFFICULTY {difficulty}"))
    base = numeric("BPM", "bpm")
    if headers.get("BASE") != b"62":  # base-62 IDs are case-sensitive, base-36 IDs are not
        bpm_table = {k.upper(): v for k, v in bpm_table.items()}
        bpm_ids = [i.upper() for i in bpm_ids]
    changes = []
    for item in bpm_hex:
        try:
            changes.append(int(item, 16))
        except ValueError:
            issues.append(("bpm", "bpm", f"invalid BPM change {item.decode()}"))
    for item in {i.decode() for i in bpm_ids}:
        value = bpm_table.get(item)
        if value is None:
            issues.append(("bpm", "bpm", f"BPM change {item} is not defined"))
        else:
            changes.append(value)
    _bpm_range(chart, base, changes, starts_with_change and bool(changes), issues)
    chart["keys"] = _bms_keys(lanes, ext, issues)
    return chart, issues


def parse_bmson(data):
    chart, issues = _empty(), []
    try:
        root = json.loads(data.decode("utf-8-sig"))
        info = root["info"]
        if not isinstance(info, dict):
            raise TypeError("info is not an object")
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        return chart, [("unreadable", "", f"invalid bmson: {error}")]

    for field in TEXT_FIELDS:
        value = info.get(field)
        if isinstance(value, str) and value.strip():
            chart[field] = value.strip()
        elif field != "subtitle":
            issues.append(("missing", field, f"no info.{field}"))

    def numeric(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return number(format(value, "f")) if abs(value) < 1e300 else None

    chart["level"] = numeric(info.get("level"))
    if chart["level"] is None:
        issues.append(("missing", "level", "no numeric info.level"))
    name = info.get("chart_name")
    if isinstance(name, str) and name.strip().lower() in DIFFICULTIES:
        chart["difficulty"] = DIFFICULTIES.index(name.strip().lower()) + 1
    else:
        issues.append(("missing", "difficulty", f"info.chart_name is {name!r}"))
    base = numeric(info.get("init_bpm"))
    if base is None:
        issues.append(("missing", "bpm", "no numeric info.init_bpm"))
    events = root.get("bpm_events")
    changes, at_start = [], False
    for event in events if isinstance(events, list) else []:
        value = numeric(event.get("bpm")) if isinstance(event, dict) else None
        if value is None:
            issues.append(("bpm", "bpm", "invalid bpm_events entry"))
            continue
        changes.append(value)
        at_start = at_start or event.get("y") == 0
    _bpm_range(chart, base, changes, at_start, issues)

    mode = info.get("mode_hint")
    generic = re.fullmatch(r"generic-(\d{1,3})keys", mode) if isinstance(mode, str) else None
    chart["keys"] = int(generic[1]) if generic else (
        _BMSON_MODES.get(mode) if isinstance(mode, str) else None)
    if chart["keys"] is None:
        issues.append(("missing", "keys", f"info.mode_hint is {mode!r}"))
    return chart, issues


def parse_chart(data, ext):
    """Return (metadata, [(code, field, detail)])."""
    ext = ext.lower()
    if len(data) > MAX_CHART_BYTES:
        return _empty(), [("unreadable", "", "chart file is too large")]
    try:
        return parse_bmson(data) if ext == ".bmson" else parse_bms(data, ext)
    except UnicodeDecodeError as error:
        return _empty(), [("unreadable", "", str(error))]
