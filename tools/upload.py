#!/usr/bin/env python3
"""Zip each scanned song and upload it to Google Drive with rclone.

Files are private. Only songs with "mirror_ok": true are shared, one file at a
time, as "Anyone with the link, Viewer". Progress is saved after every song; run
the same command again to continue.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

import library as lib
from archives import fix_name
from drive import DriveError, Sharing, rclone

STORED = {".ogg", ".mp3", ".flac", ".mp4", ".wmv", ".webm", ".png", ".jpg", ".jpeg",
          ".zip", ".7z", ".rar"}
MAX_FAILURES = 3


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
                    raise DriveError(f"unreadable file name {name!r}")
                method = zipfile.ZIP_STORED if path.suffix.lower() in STORED else zipfile.ZIP_DEFLATED
                out.write(path, f"{top}/{inner}", compress_type=method)
    os.replace(partial, target)


def upload(local, remote):
    """Upload one file, check it, and return its Drive ID and size."""
    # --checksum skips the transfer if an interrupted run had already finished it.
    rclone("copyto", "--checksum", "--drive-stop-on-upload-limit", str(local.absolute()), remote)
    info = json.loads(rclone("lsjson", "--stat", "--hash", remote))
    with open(local, "rb") as handle:
        digest = hashlib.file_digest(handle, "md5").hexdigest()
    if info.get("Size") != local.stat().st_size or (info.get("Hashes") or {}).get("md5") != digest:
        raise DriveError("the file on Drive does not match the local zip")
    if not info.get("ID"):
        raise DriveError("rclone returned no file ID; is the remote a Google Drive?")
    return info["ID"], info["Size"]


def check_folder(sharing, remote, folder):
    """Stop if the upload folder is public, because every file in it would be too."""
    rclone("mkdir", f"{remote}:{folder}")
    # lsjson --stat leaves out the ID of a folder, so look it up in its parent.
    parent, _, name = folder.strip("/").rpartition("/")
    ids = [d.get("ID") for d in json.loads(rclone("lsjson", "--dirs-only", f"{remote}:{parent}"))
           if d["Name"] == name]
    if not ids or None in ids:
        raise DriveError("rclone returned no folder ID; is the remote a Google Drive?")
    if any(sharing.public(i) for i in ids):
        raise DriveError(f"the {folder} folder is shared with anyone; make it private first")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", default="gdrive", help="rclone remote name (default: gdrive)")
    parser.add_argument("--folder", default="BMS", help="folder on Drive (default: BMS)")
    parser.add_argument("--limit", type=int,
                        help="upload at most this many songs; 0 only updates sharing")
    parser.add_argument("--redo", action="append", default=[], metavar="ID",
                        help="upload this song again (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="only list what would change")
    lib.add_common_arguments(parser)
    args = parser.parse_args(argv)
    if not args.folder.strip("/"):
        parser.error("--folder cannot be the top of your Drive")

    with lib.lock(args.work):
        library, index = lib.load_library(args.library), lib.load_index(args.work)
        if not library["songs"]:
            print("No scanned songs yet; run tools/scan.py first")
            return 0
        overrides = lib.load_overrides(args.overrides)
        for song in library["songs"]:
            lib.apply_links(song, song, overrides.get(song["id"], {}))
        unknown = set(args.redo) - {s["id"] for s in library["songs"]}
        if unknown:
            parser.error("no such song: " + ", ".join(sorted(unknown)))

        def allowed(song):
            return song["mirror_ok"] is True

        # The index remembers the last confirmed state, so only changes need a request.
        changes = [s for s in library["songs"] if s["drive_file_id"]
                   and index.get(s["id"], {}).get("shared") is not allowed(s)]
        changes.sort(key=allowed)  # withdraw first
        todo = [s for s in library["songs"] if not s["drive_file_id"] or s["id"] in args.redo]
        todo = todo[:args.limit] if args.limit is not None else todo
        if args.dry_run:
            for song in changes:
                print(("share     " if allowed(song) else "keep private ") + zip_name(song))
            for song in todo:
                print(("upload, share   " if allowed(song) else "upload, private ") + zip_name(song))
            print(f"{len(todo)} songs to upload, {len(changes)} sharing settings to check")
            return 0
        lib.save_library(args.library, library)
        if not todo and not changes:
            print("Nothing to do")
            return 0
        if not shutil.which("rclone"):
            parser.error("rclone is not installed")

        sharing = Sharing(args.remote)

        def set_sharing(song, file_id):
            entry = index.setdefault(song["id"], {})
            entry.pop("shared", None)  # unknown until confirmed
            lib.save_index(args.work, index)
            sharing.set(file_id, allowed(song))
            entry["shared"] = allowed(song)
            lib.save_index(args.work, index)

        def change_sharing(song):
            print(f"[{'share' if allowed(song) else 'private'}] {zip_name(song)}", flush=True)
            set_sharing(song, song["drive_file_id"])

        def upload_song(song):
            entry = index.get(song["id"], {})
            # Keep the first name, so a corrected title never leaves a second copy on Drive.
            name = entry.get("zipName") or zip_name(song)
            print(f"[upload] {name}", flush=True)
            source = entry.get("source")
            if not source or not Path(source).is_dir():
                raise DriveError("source folder is missing; run scan again")
            if entry.get("zipName") != name:
                entry["zipName"] = name
                lib.save_index(args.work, index)
            local = args.work / "zips" / f"{song['id']}.zip"
            build_zip(source, local, name[:-len(".zip")])
            file_id, size = upload(local, f"{args.remote}:{args.folder}/{name}")
            set_sharing(song, file_id)
            song["drive_file_id"], song["size"] = file_id, size
            lib.save_library(args.library, library)
            local.unlink()

        failed = in_a_row = 0
        steps = [(change_sharing, s) for s in changes if not allowed(s)]
        steps += [(None, None)]
        steps += [(change_sharing, s) for s in changes if allowed(s)]
        steps += [(upload_song, s) for s in todo]
        for step, song in steps:
            try:
                if step is None:  # withdrawing never waits for this check
                    check_folder(sharing, args.remote, args.folder)
                else:
                    step(song)
            except (DriveError, OSError, ValueError) as error:
                failed += 1
                in_a_row += 1
                print(f"  failed: {error}", file=sys.stderr, flush=True)
                if step is None or in_a_row >= MAX_FAILURES:
                    print("Stopped. Fix the problem and run again.", file=sys.stderr)
                    break
                continue
            in_a_row = 0
        done = [s for s in library["songs"] if s["drive_file_id"]]
        print(f"{len(done)} of {len(library['songs'])} songs are on Drive, "
              f"{sum(map(allowed, done))} allowed to be public, {failed} failed this time")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
