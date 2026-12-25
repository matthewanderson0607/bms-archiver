"""Shared file handling for the scan and upload scripts."""
import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def add_common_arguments(parser):
    parser.add_argument("--work", type=Path, default=ROOT / "work",
                        help="folder for extracted songs and progress (default: work/)")
    parser.add_argument("--library", type=Path, default=ROOT / "data" / "library.json")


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
    """Load the library. Sample songs never mix with real ones."""
    if path.exists():
        library = json.loads(path.read_text("utf-8"))
        if not library.get("sample"):
            return library
    return {"version": 1, "sample": False, "songs": []}


def save_library(path, library):
    library["songs"].sort(key=lambda s: (s["events"], (s["title"] or "").casefold(), s["id"]))
    rows = ",\n".join(json.dumps(s, ensure_ascii=False, separators=(",", ":"))
                      for s in library["songs"])
    write_text(path, '{"version":1,"sample":%s,"songs":[\n%s\n]}\n'
               % (json.dumps(bool(library.get("sample"))), rows))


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
