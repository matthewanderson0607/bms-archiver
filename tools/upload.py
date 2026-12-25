#!/usr/bin/env python3
"""Zip each scanned song and upload it to Google Drive with rclone.

Files stay private: this script never creates a share link. Progress is saved
after every song; run the same command again to continue.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import library as lib
from archives import fix_name

STORED = {".ogg", ".mp3", ".flac", ".mp4", ".wmv", ".webm", ".png", ".jpg", ".jpeg",
          ".zip", ".7z", ".rar"}
MAX_FAILURES = 3


class UploadError(Exception):
    pass


def zip_name(song):
    """'Artist - Title [id].zip', safe on every system."""
    label = " - ".join(v for v in (song["artist"], song["title"]) if v)
    label = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", label).strip(" .")
    while len(label.encode("utf-8")) > 150:
        label = label[:-1]
    return f"{label.strip()} [{song['id']}].zip".strip()


def build_zip(source, target, top):
    """Write the song folder to a zip that only appears once complete."""
    partial = target.with_name(target.name + ".partial")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(partial, "w", strict_timestamps=False) as out:
        for folder, dirs, files in os.walk(source):
            dirs.sort()
            for name in sorted(files):
                path = Path(folder, name)
                if path.is_symlink():
                    continue
                inner = fix_name(str(path.relative_to(source)))
                if inner is None:
                    raise UploadError(f"unreadable file name {name!r}")
                method = zipfile.ZIP_STORED if path.suffix.lower() in STORED else zipfile.ZIP_DEFLATED
                out.write(path, f"{top}/{inner}", compress_type=method)
    os.replace(partial, target)


def rclone(*args):
    result = subprocess.run(["rclone", *args], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, errors="replace")
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise UploadError(lines[-1] if lines else f"rclone exit code {result.returncode}")
    return result.stdout


def upload(local, remote):
    """Upload one file, check it, and return its Drive record."""
    # --checksum skips the transfer if an interrupted run had already finished it.
    rclone("copyto", "--checksum", "--drive-stop-on-upload-limit", str(local.absolute()), remote)
    info = json.loads(rclone("lsjson", "--stat", "--hash", remote))
    with open(local, "rb") as handle:
        digest = hashlib.file_digest(handle, "md5").hexdigest()
    if info.get("Size") != local.stat().st_size or (info.get("Hashes") or {}).get("md5") != digest:
        raise UploadError("the file on Drive does not match the local zip")
    if not info.get("ID"):
        raise UploadError("rclone returned no file ID; is the remote a Google Drive?")
    return {"fileId": info["ID"], "size": info["Size"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", default="gdrive", help="rclone remote name (default: gdrive)")
    parser.add_argument("--folder", default="BMS", help="folder on Drive (default: BMS)")
    parser.add_argument("--limit", type=int, help="stop after this many songs")
    parser.add_argument("--redo", action="append", default=[], metavar="ID",
                        help="upload this song again (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="only list what would be uploaded")
    lib.add_common_arguments(parser)
    args = parser.parse_args(argv)

    with lib.lock(args.work):
        library, index = lib.load_library(args.library), lib.load_index(args.work)
        unknown = set(args.redo) - {s["id"] for s in library["songs"]}
        if unknown:
            parser.error("no such song: " + ", ".join(sorted(unknown)))
        todo = [s for s in library["songs"] if not s["drive"] or s["id"] in args.redo]
        todo = todo[:args.limit] if args.limit is not None else todo
        if args.dry_run:
            for song in todo:
                print(zip_name(song))
            print(f"{len(todo)} songs to upload")
            return 0
        if todo and not shutil.which("rclone"):
            parser.error("rclone is not installed")

        failed = in_a_row = 0
        for position, song in enumerate(todo, 1):
            entry = index.get(song["id"], {})
            # Keep the first name, so a corrected title never leaves a second copy on Drive.
            name = entry.get("zipName") or zip_name(song)
            print(f"[{position}/{len(todo)}] {name}", flush=True)
            local = args.work / "zips" / f"{song['id']}.zip"
            try:
                source = entry.get("source")
                if not source or not Path(source).is_dir():
                    raise UploadError("source folder is missing; run scan again")
                if entry.get("zipName") != name:
                    entry["zipName"] = name
                    lib.save_index(args.work, index)
                build_zip(source, local, name[:-len(".zip")])
                song["drive"] = upload(local, f"{args.remote}:{args.folder}/{name}")
            except (UploadError, OSError, ValueError) as error:
                failed += 1
                in_a_row += 1
                print(f"  failed: {error}", file=sys.stderr, flush=True)
                if in_a_row >= MAX_FAILURES:
                    print("Stopped after repeated failures. Fix the problem and run again.",
                          file=sys.stderr)
                    break
                continue
            in_a_row = 0
            lib.save_library(args.library, library)
            local.unlink()
        done = sum(1 for s in library["songs"] if s["drive"])
        print(f"{done} of {len(library['songs'])} songs are on Drive, {failed} failed this time")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
