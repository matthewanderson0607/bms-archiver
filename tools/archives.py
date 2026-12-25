"""Extract untrusted archives safely. Nothing taken from an archive is ever run."""
import errno
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from bms_parser import decode_bytes

ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".lzh", ".lha", ".tar", ".tgz", ".gz", ".bz2", ".xz"}
UNSUPPORTED_EXTS = {".gca", ".dgca", ".ace", ".arj", ".cab", ".sit", ".zst", ".iso", ".img"}
_OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".jar", ".apk", ".exe"}
_LATER_PART = re.compile(r"\.(r\d\d|z\d\d|\d{3})$")


class ArchiveError(Exception):
    pass


def is_archive(path):
    """True for an archive, or for the first part of a split one."""
    name = path.name.lower()
    if re.search(r"\.part\d+\.rar$", name):
        return bool(re.search(r"\.part0*1\.rar$", name))
    if path.suffix.lower() in ARCHIVE_EXTS or re.search(r"\.(zip|7z|rar)\.001$", name):
        return True
    if path.suffix.lower() in _OFFICE_EXTS or _LATER_PART.search(name) or not path.is_file():
        return False
    # A missing or odd extension: recognise ZIP, 7z, RAR and LZH by their first bytes.
    with open(path, "rb") as handle:
        head = handle.read(7)
    return head.startswith((b"PK\x03\x04", b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07")) or (
        head[2:5] == b"-lh" and head[6:7] == b"-")


def fix_name(name):
    """Repair a file name whose raw bytes were not UTF-8; None if that is not possible."""
    try:
        name.encode("utf-8")
        return name
    except UnicodeEncodeError:
        return decode_bytes(os.fsencode(name))


def zip_entry_name(info):
    """Return (name, certain) for a ZIP entry, decoding Shift-JIS names."""
    if info.flag_bits & 0x800 or info.filename != info.orig_filename:
        return info.filename, True
    try:
        name = decode_bytes(info.orig_filename.encode("cp437"))
    except UnicodeEncodeError:
        name = None
    return (name, True) if name is not None else (info.filename, False)


def _extract_zip(archive, dest):
    notes = []
    with zipfile.ZipFile(archive) as source:
        infos = source.infolist()
        if any(info.flag_bits & 1 for info in infos):
            raise ArchiveError("password-protected")
        if sum(info.file_size for info in infos) > shutil.disk_usage(dest).free:
            raise OSError(errno.ENOSPC, "not enough free disk space")
        for info in infos:
            name, certain = zip_entry_name(info)
            if not certain:
                notes.append(f"unknown file name encoding: {name!r}")
            name = name.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if ".." in parts or "\0" in name:
                raise ArchiveError(f"unsafe path {name!r}")
            if not parts:
                continue
            target = dest.joinpath(*parts)
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(info) as reader, open(target, "wb") as writer:
                shutil.copyfileobj(reader, writer, 1024 * 1024)
    return notes


def _check_space(seven, archive, dest):
    """Stop before a long extraction that cannot fit; event packages reach 24 GiB."""
    result = subprocess.run([seven, "l", "-slt", "-ba", "-p", "--", str(archive)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    size = sum(int(n) for n in re.findall(rb"^Size = (\d+)", result.stdout, re.MULTILINE))
    if size > shutil.disk_usage(dest).free:
        raise OSError(errno.ENOSPC, f"{archive.name} needs {size / 2**30:.1f} GiB of free space")


def _extract_external(archive, dest):
    archive = archive.absolute()
    seven = shutil.which("7z") or shutil.which("7zz")
    unar = shutil.which("unar")
    commands = []
    if unar:
        # The encoding only applies to names that are not stored as Unicode.
        commands.append([unar, "-quiet", "-no-directory", "-no-recursion", "-force-overwrite",
                         "-encoding", "cp932", "-output-directory", str(dest), str(archive)])
    if seven:
        commands.append([seven, "x", "-y", "-p", f"-o{dest}", "--", str(archive)])
        _check_space(seven, archive, dest)
    if archive.suffix.lower() not in (".rar", ".lzh", ".lha", ".zip"):
        commands.reverse()
    if not commands:
        raise ArchiveError("install unar and p7zip-full to read this archive")
    problem = ""
    for command in commands:
        shutil.rmtree(dest)
        dest.mkdir()
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        if result.returncode == 0:
            return []
        if shutil.disk_usage(dest).free < 1024 * 1024:
            raise OSError(errno.ENOSPC, "not enough free disk space")
        lines = result.stdout.decode("utf-8", "replace").strip().splitlines()
        problem = f"{Path(command[0]).name}: {lines[-1] if lines else 'failed'}"
    raise ArchiveError(problem)


def _clean(dest):
    """Drop links, remove execute bits and repair names left by external tools."""
    notes = []
    for folder, dirs, files in os.walk(dest, topdown=False):
        for name in dirs + files:
            path = Path(folder, name)
            if path.is_symlink():
                path.unlink()
                notes.append(f"removed link {name!r}")
                continue
            path.chmod(0o755 if path.is_dir() else 0o644)
            fixed = fix_name(name)
            if fixed is None or "\ufffd" in fixed:
                notes.append(f"unknown file name encoding: {name!r}")
            elif fixed != name and "/" not in fixed and not Path(folder, fixed).exists():
                path.rename(Path(folder, fixed))
    return notes


def extract(archive, dest):
    """Extract into dest, which only appears once complete. Return notes for review."""
    partial = dest.with_name(dest.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        notes = None
        with open(archive, "rb") as handle:
            zip_magic = handle.read(4) == b"PK\x03\x04"
        if zip_magic or archive.suffix.lower() == ".zip":
            try:
                notes = _extract_zip(archive, partial)
            except (zipfile.BadZipFile, NotImplementedError):
                pass  # a split file or rare compression; let another tool try
        if notes is None:
            notes = _extract_external(archive, partial)
        notes += _clean(partial)
        partial.rename(dest)
        return notes
    except OSError as error:
        shutil.rmtree(partial, ignore_errors=True)
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise SystemExit(f"Stopped: {error}. Free some space and run again.")
        raise ArchiveError(str(error))
    except Exception as error:  # damaged archives raise many different errors
        shutil.rmtree(partial, ignore_errors=True)
        raise error if isinstance(error, ArchiveError) else ArchiveError(repr(error))
