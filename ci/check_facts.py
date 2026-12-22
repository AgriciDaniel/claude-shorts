#!/usr/bin/env python3
"""List the outside facts in docs/facts.json whose re-check date has come.

Usage: python3 -I ci/check_facts.py [--file FILE] [--today YYYY-MM-DD]
Prints Markdown, works offline and changes nothing.
Exit codes: 0 nothing is due, 1 something is due, 2 the file cannot be used.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

FACTS = Path(__file__).resolve().parent.parent / "docs/facts.json"
FIELDS = ("id", "fact", "value", "used_in", "source", "source_date", "opened", "recheck_by", "note")


def is_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def problems(document, root=None):
    """What is wrong with the ledger, one line each. With root, used_in files must exist."""
    facts = document.get("facts") if isinstance(document, dict) else None
    if not isinstance(facts, list) or not facts:
        return ['it needs a list "facts" with at least one entry']
    found, seen = [], set()
    for number, entry in enumerate(facts, 1):
        if not isinstance(entry, dict):
            found.append(f"entry {number} is not an object")
            continue
        name = entry.get("id") or f"entry {number}"
        missing = [field for field in FIELDS if field not in entry]
        if missing:
            found.append(f"{name}: add {', '.join(missing)}")
            continue
        if name in seen:
            found.append(f"{name}: this id is used twice")
        seen.add(name)
        for field in ("id", "fact", "value", "source_date"):
            if not isinstance(entry[field], str) or not entry[field].strip():
                found.append(f"{name}: {field} must be text")
        if not str(entry["source"]).startswith("https://"):
            found.append(f"{name}: source must be an https address")
        if not is_date(entry["recheck_by"]):
            found.append(f"{name}: recheck_by must be a date like 2027-01-31")
        if entry["opened"] is None:
            if not entry["note"]:
                found.append(f"{name}: opened is null, so say in note who saw the source and when")
        elif not is_date(entry["opened"]):
            found.append(f"{name}: opened must be a date like 2027-01-31, or null if nobody could open it")
        used = entry["used_in"]
        if not isinstance(used, list) or not used or not all(isinstance(path, str) for path in used):
            found.append(f"{name}: used_in must list at least one file")
        elif root:
            found += [f"{name}: used_in names {path}, which does not exist" for path in used if not (root / path).is_file()]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", type=Path, default=FACTS)
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        document = json.loads(args.file.read_text("utf-8"))
        wrong = problems(document)
    except (OSError, ValueError) as e:
        wrong = [str(e)]
    if wrong:
        print(f"ERROR: {args.file} cannot be used. Correct this and run again:", *wrong, sep="\n  ", file=sys.stderr)
        return 2
    due = sorted((f["recheck_by"], f["id"], f["fact"], f["source"], f["used_in"]) for f in document["facts"]
                 if date.fromisoformat(f["recheck_by"]) <= args.today)
    if not due:
        print(f"No outside fact is due on {args.today}.")
        return 0
    print(f"{len(due)} outside facts in `docs/facts.json` are due for a new check on {args.today}.")
    print("Open each source. Correct the value there and in the files that use it, then set `opened`,")
    print("`source_date` and a new `recheck_by`: platform limits and prices 90 days, versions 60 days, the rest 180 days.\n")
    for when, name, fact, source, used in due:
        print(f"- [ ] {when} `{name}`: {fact}. Source: {source} . Used in: {', '.join(f'`{path}`' for path in used)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
