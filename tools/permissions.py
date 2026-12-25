"""Find sentences about redistribution in readme files, for a person to judge."""
import html
import re
from pathlib import Path

MAX_BYTES = 1024 * 1024
MAX_MATCHES = 10
TEXT_EXTS = {".txt", ".md", ".htm", ".html", ".nfo", ".1st"}
DOCUMENT_EXTS = {".pdf", ".doc", ".docx", ".rtf"}
_STATEMENT = re.compile(
    r"再配布|再頒布|再配信|二次配布|二次頒布|無断配布|無断使用|転載|再アップ|ミラー(?:サイト|リンク|配布)"
    r"|配布\s*(?:は|を|も|自由|禁止|可|不可|OK|NG)"
    r"|재배포|재업로드|무단\s*(?:배포|전재|복제)|배포\s*(?:금지|가능|자유)"
    r"|re-?\s?distribut|re-?upload|re-?post(?:ing|ed)?\b|distribut(?:e|ion|ing)\b"
    r"|mirror(?:ed|ing|\s+(?:site|link|download))|creative\s+commons|\bCC0\b|\bCC[ -]BY"
    r"|all\s+rights\s+reserved", re.IGNORECASE)


def is_readme(name):
    extension = Path(name).suffix.lower()
    if name.startswith("._"):
        return False
    return extension in TEXT_EXTS or (
        "readme" in name.lower() and (not extension or extension in DOCUMENT_EXTS))


def _readings(data):
    """Yield the text in each likely encoding; wrong ones do not match the search words."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        yield data.decode("utf-16", "replace")
        return
    try:
        yield data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    yield data.decode("cp932", "replace")
    yield data.decode("cp949", "replace")


def find_statements(path):
    """Return the matching lines, each with its neighbours for context."""
    name = path.name.lower()
    if path.suffix.lower() in DOCUMENT_EXTS:
        return ["this readme format is not searched; open it yourself"]
    with open(path, "rb") as handle:
        data = handle.read(MAX_BYTES)
    for text in _readings(data):
        if name.endswith((".htm", ".html")):
            text = html.unescape(re.sub(r"<[^>]*>", " ", text))
        lines = [" ".join(line.split()) for line in text.splitlines()]
        lines = [line for line in lines if line]
        hits = [i for i, line in enumerate(lines) if _STATEMENT.search(line)]
        if not hits:
            continue
        spans = []
        for i in hits:
            if spans and i - 1 <= spans[-1][1]:
                spans[-1][1] = i + 1
            else:
                spans.append([max(0, i - 1), i + 1])
        found = [" / ".join(lines[a:b + 1]) for a, b in spans[:MAX_MATCHES]]
        return [s if len(s) <= 600 else s[:600] + "…" for s in found]
    return []
