#!/usr/bin/env python3
"""Withdraw songs: remove their download, chart pages and music, and stop sharing their Drive files.

The private copy stays on Drive. The decision is saved in data/overrides.json, so
later scans and uploads keep it. Run the same command again if it fails.
"""
import argparse
import sys

import library as lib
from drive import DriveError, Sharing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+", metavar="SONG_ID")
    parser.add_argument("--note", help="reason, saved as permission_note (public)")
    parser.add_argument("--remote", default="gdrive", help="rclone remote name (default: gdrive)")
    lib.add_common_arguments(parser)
    args = parser.parse_args(argv)

    with lib.lock(args.work):
        library, index = lib.load_library(args.library), lib.load_index(args.work)
        overrides = lib.load_overrides(args.overrides)
        songs = {s["id"]: s for s in library["songs"]}
        unknown = [i for i in args.ids if i not in songs]
        if unknown:
            parser.error("no such song: " + ", ".join(unknown))

        for song_id in args.ids:
            fixes = overrides.setdefault(song_id, {})
            fixes.update(direct_url=None, mirror_ok=False, chart_view=False, audio_ok=False)
            if args.note:
                fixes["permission_note"] = args.note
            lib.apply_links(songs[song_id], songs[song_id], fixes)
            for chart in songs[song_id]["charts"]:
                chart["notes"] = None
            index.get(song_id, {}).pop("shared", None)  # unknown until confirmed
        lib.save_overrides(args.overrides, overrides)
        lib.save_index(args.work, index)
        lib.save_library(args.library, library)
        for song_id in args.ids:
            lib.chart_file(args.library, song_id).unlink(missing_ok=True)
            lib.audio_file(args.library, song_id).unlink(missing_ok=True)

        sharing, failed = Sharing(args.remote), 0
        for song_id in args.ids:
            song = songs[song_id]
            label = f"{song['title'] or 'Unknown title'} [{song_id}]"
            if not song["drive_file_id"]:
                print(f"{label}: download removed; it has no file on Drive")
                continue
            try:
                sharing.set(song["drive_file_id"], False)
            except (DriveError, OSError, ValueError) as error:
                failed += 1
                print(f"{label}: STILL SHARED? {error}", file=sys.stderr)
                continue
            index.setdefault(song_id, {})["shared"] = False
            lib.save_index(args.work, index)
            print(f"{label}: download removed and Drive file private")
        print("Commit and push the data folder to update the website.")
        if failed:
            print("Some files may still be public. Run the same command again.", file=sys.stderr)
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
