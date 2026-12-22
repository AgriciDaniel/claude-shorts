#!/usr/bin/env python3
"""Delete the files of one run, after a person approved exactly that list.

Deletes only names that shorts_run.KNOWN lists, inside a folder that shorts_run made.
Everything else in the folder, the source video and the output folder stay.

Usage:
    cleanup.py --run DIR --dry-run   print what would be deleted, delete nothing
    cleanup.py --run DIR             make a plan and ask for approval (exit 3); the approved plan deletes

Exit codes: 0 done, 1 refused or failed (JSON with "error" on stderr), 2 usage, 3 needs a person's approval.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import approval_gate  # noqa: E402
import shorts_run  # noqa: E402
from installer import human, short_list  # noqa: E402

# A permission prompt shows 20 detail lines. Leave room for the line about kept files.
MOST_LINES = 18


def sort_out(run):
    """The files to delete with their sizes, and the names that stay."""
    delete, keep = {}, []
    for folder, inner, names in os.walk(run.dir):
        base = Path(folder)
        for name in (*names, *(d for d in inner if (base / d).is_symlink())):
            rel = (base / name).relative_to(run.dir).as_posix()
            try:
                path = run.inside(rel)  # refuses unknown names and links
            except shorts_run.RunError:
                keep.append(rel)
                continue
            source_or_output = path.resolve() == run.input or (output_inside(run) and run.output_dir in path.parents)
            if shorts_run.KNOWN.fullmatch(rel) and not source_or_output:
                delete[rel] = path.stat().st_size
            else:
                keep.append(rel)
    return dict(sorted(delete.items())), sorted(keep)


def output_inside(run):
    """Somebody may have chosen a folder inside the run as output folder. It stays then."""
    return run.output_dir == run.dir or run.dir in run.output_dir.parents


def describe(delete, keep):
    lines = [f"{human(size):>9}  {rel}" for rel, size in delete.items()]
    if len(lines) > MOST_LINES:
        groups = {}
        for rel, size in delete.items():
            groups.setdefault(rel.rpartition("/")[0], []).append((rel, size))
        lines = [f"{human(size):>9}  {rel}" for rel, size in groups.pop("", [])]
        lines += [f"{human(sum(size for _, size in files)):>9}  {name}/ {len(files)} files, {files[0][0]} to {files[-1][0]}"
                  for name, files in groups.items()]
    if keep:
        lines.append(f"KEEP, not from the run ({len(keep)}): {short_list(keep)}")
    return lines


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Delete the files of one run, after a person approved it.")
    parser.add_argument("--run", required=True, metavar="DIR", help="the run folder that shorts_run.py new printed")
    parser.add_argument("--dry-run", action="store_true", help="print the list and delete nothing")
    approval_gate.add_plan_argument(parser)
    args = parser.parse_args()
    try:
        run = shorts_run.Run(args.run)
        delete, keep = sort_out(run)
    except shorts_run.RunError as exc:
        shorts_run.fail(exc)
    except OSError as exc:
        shorts_run.fail(f"Cannot read {args.run} ({exc.strerror}). Nothing was deleted")

    if args.dry_run:
        print(json.dumps({"run_dir": str(run.dir), "would_delete": delete, "bytes": sum(delete.values()), "keep": keep},
                         indent=2, ensure_ascii=False))
        return

    approval_gate.gate_or_exit(
        args.plan, app="claude-shorts", action="delete the temporary files of one run", target=str(run.dir),
        items=len(delete), max_cost_usd="0", details=describe(delete, keep), params={"files": delete, "keep": keep})

    try:
        # run.json goes last: without it a second try would not know this folder.
        for rel in sorted(delete, key=lambda name: name == shorts_run.MARK):
            run.inside(rel).unlink()
    except (OSError, shorts_run.RunError) as exc:
        shorts_run.fail(f"The cleanup stopped: {exc}. Fix that, then run cleanup.py again")
    for folder in (*(run.dir / name for name in shorts_run.FOLDERS.values()), run.dir):
        try:
            if folder != run.output_dir and not folder.is_symlink():
                folder.rmdir()
        except OSError:
            pass  # something that stays is in it
    print(json.dumps({"deleted": len(delete), "bytes": sum(delete.values()), "kept": keep, "run_dir": str(run.dir),
                      "run_dir_removed": not run.dir.exists()}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
