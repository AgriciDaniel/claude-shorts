#!/usr/bin/env python3
"""Apply corrections to the captions, so that nobody rewrites the transcript by hand.

Usage:
    clean_captions.py --run RUN_DIR
    clean_captions.py --transcript transcript.json [--corrections corrections.json] --output cleaned.json

corrections.json names words by their number in captions[]:
    {"remove": [12, 13, [40, 44]], "replace": {"57": "Three", "91": "of"}}
A pair in "remove" is a range, both ends included. In English, the sounds um, uh,
erm, uhm and hmm go without being listed. Words such as "like" or "right" go only
when they are listed. Times never change and the segments are copied as they are.
Exit codes: 0 done, 1 failed or refused (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shorts_run  # noqa: E402
from check_segments import BIDI, CONTROL, read_json  # noqa: E402
from shorts_run import RunError  # noqa: E402
from transcribe import check_source  # noqa: E402

FILLERS = {"um", "uh", "erm", "uhm", "hmm"}
MAX_CHARS = 40
MAX_REMOVED = 0.3
SENTENCE_END = re.compile(r"[.?!]+(?=[\"'”’)\]]*$)")
# faster-whisper writes these languages without a space before each word.
NO_SPACE_LANGUAGES = {"zh", "ja", "th", "lo", "my", "yue"}
NO_SPACE_LETTERS = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u3040-\u30ff\u3400-\u9fff]")


def read_corrections(data, count):
    """Return (set of numbers to remove, {number: new text}), or refuse with every problem listed."""
    problems = [f'"{key}" is not known. Use "remove" and "replace"' for key in data if key not in ("remove", "replace")]
    remove, replace = set(), {}

    def known(value):
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < count

    listed, changes = data.get("remove", []), data.get("replace", {})
    if not isinstance(listed, list):
        problems.append('"remove" must be a list of numbers and [first, last] pairs')
        listed = []
    if not isinstance(changes, dict):
        problems.append('"replace" must be an object such as {"57": "Three"}')
        changes = {}
    for item in listed:
        if known(item):
            remove.add(item)
        elif isinstance(item, list) and len(item) == 2 and all(map(known, item)) and item[0] <= item[1]:
            remove.update(range(item[0], item[1] + 1))
        else:
            problems.append(f"remove {json.dumps(item)}: use a number from 0 to {count - 1}, or a [first, last] pair")
    for key, text in changes.items():
        if not re.fullmatch(r"[0-9]{1,9}", key) or int(key) >= count:
            problems.append(f"replace {json.dumps(key)}: use a number from 0 to {count - 1}")
        elif not isinstance(text, str) or not text.strip():
            problems.append(f'replace {key}: the new text is empty. To drop a word, list it in "remove"')
        elif CONTROL.search(text) or BIDI.search(text):
            problems.append(f"replace {key}: the new text has a line break or a hidden control character")
        elif len(text.strip()) > MAX_CHARS:
            problems.append(f"replace {key}: the new text has more than {MAX_CHARS} characters for one word")
        else:
            replace[int(key)] = text.strip()
    problems += [f'{i} is in "remove" and in "replace". Keep one of them' for i in sorted(remove & replace.keys())]
    if problems:
        shorts_run.fail(f"The corrections have {len(problems)} problem(s). Correct them and run this again", problems=problems)
    return remove, replace


def without_spaces(texts, language):
    """Is this a language that is written without spaces between words?"""
    if language:
        return language in NO_SPACE_LANGUAGES
    return bool(NO_SPACE_LETTERS.search("".join(texts)))


def is_filler(texts, i):
    word = "".join(c for c in texts[i].lower() if c.isalnum())
    # "Uh-huh" is a real answer; it comes as " Uh" and "-huh".
    return word in FILLERS and not "".join(texts[i + 1:i + 2]).startswith("-")


def capital(text):
    """A capital for the first letter, unless the word has its own form, such as iPhone."""
    if any(c.isupper() for c in text):
        return text
    first = next((i for i, c in enumerate(text) if c.isalpha()), None)
    if first is None or len(text[first].upper()) != 1:
        return text
    return text[:first] + text[first].upper() + text[first + 1:]


def clean(texts, remove, replace, language=None):
    """Return the new text of every word, None for a removed one."""
    new = list(texts)
    if not without_spaces(texts, language):
        # A transcript that somebody rewrote can have lost its spaces. Captions need them.
        if sum(t.startswith(" ") for t in texts) < len(texts) / 2:
            new = [t if t.startswith((" ", "-", "'", "’", "%")) else " " + t for t in texts]
    for i, text in replace.items():
        new[i] = (" " if new[i][:1].isspace() else "") + text
    for i in remove:
        new[i] = None

    i = 0
    while i < len(new):
        if new[i] is not None:
            i += 1
            continue
        first = i
        while i < len(new) and new[i] is None:
            i += 1
        gone = [texts[n].strip() for n in range(first, i)]
        marks = [m.group() for m in map(SENTENCE_END.search, gone) if m]
        before = new[first - 1] if first else None
        # "the U.S. um government": a small letter shows that no sentence began here.
        letter = next((c for c in gone[0] if c.isalpha()), "")
        began = (before is None or bool(SENTENCE_END.search(before.rstrip()))) and not letter.islower()
        if marks and before is not None and not SENTENCE_END.search(before.rstrip()):
            new[first - 1] = before.rstrip().rstrip(",;:") + marks[0]
        if (began or marks) and i < len(new):
            new[i] = capital(new[i])
    return new


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Apply corrections to the captions of a transcript.")
    parser.add_argument("--run", metavar="RUN_DIR", help="run folder; fills in all paths")
    parser.add_argument("--transcript", help="transcript.json (without --run)")
    parser.add_argument("--corrections", help="corrections.json (without --run); leave out to remove only um, uh and the like")
    parser.add_argument("--output", help="JSON file to write (without --run)")
    parser.add_argument("--allow-large", action="store_true", help="accept corrections that remove more than 30 percent of the words")
    args = parser.parse_args()
    if args.run and (args.transcript or args.corrections or args.output):
        parser.error("--run already knows all paths. Leave out the others")
    if not args.run and not (args.transcript and args.output):
        parser.error("give --run RUN_DIR, or --transcript FILE and --output FILE")

    try:
        run = shorts_run.Run(args.run) if args.run else None
        if run:
            source, corrections, output = (run.path(n) for n in ("transcript", "corrections", "transcript_cleaned"))
            corrections = corrections if corrections.exists() else None
        else:
            source, corrections, output = args.transcript, args.corrections, Path(args.output).expanduser()
            if output.exists() and os.path.samefile(source, output):
                raise RunError("--output is the transcript itself. Name another file, so the word numbers stay right")
        data = read_json(source, "transcript")
        if run:
            check_source(data, run)
        captions = data.get("captions")
        if not isinstance(captions, list) or not captions or not all(
                isinstance(c, dict) and isinstance(c.get("text"), str) for c in captions):
            raise RunError(f'{source} has no usable "captions". Run transcribe.py again')
        if run and corrections and corrections.stat().st_mtime < source.stat().st_mtime:
            raise RunError("corrections.json is older than transcript.json, so its word numbers may be wrong. "
                           "Read transcript.txt again and write corrections.json again")

        listed, replace = read_corrections(read_json(corrections, "corrections file") if corrections else {}, len(captions))
        if len(listed) > len(captions) * MAX_REMOVED and not args.allow_large:
            raise RunError(f"The corrections remove {len(listed)} of {len(captions)} words, more than 30 percent. "
                           "Check the numbers, or add --allow-large if that is meant")
        texts, language = [c["text"] for c in captions], data.get("language")
        fillers = set()
        if not language or language == "en":
            fillers = {i for i in range(len(texts)) if is_filler(texts, i)} - listed - replace.keys()
        if len(listed | fillers) == len(captions):
            raise RunError("No words would be left. Check the corrections")

        new = clean(texts, listed | fillers, replace, language)
        output.parent.mkdir(parents=True, exist_ok=True)
        shorts_run.write_json(output, {
            **data, "captions": [{**c, "text": t} for c, t in zip(captions, new) if t is not None]})

        changed = [{"index": i, "old": old.strip(), "new": None if t is None else t.strip()}
                   for i, (old, t) in enumerate(zip(texts, new)) if t is None or t.strip() != old.strip()]
        print(json.dumps({
            "action": "clean_captions",
            "output": str(output),
            "words_before": len(texts),
            "words_after": sum(t is not None for t in new),
            "removed_as_listed": len(listed),
            "removed_fillers": len(fillers),
            "replaced": len(replace),
            "changed_count": len(changed),
            "changed": changed[:50],
        }, indent=2, ensure_ascii=False))
    except RunError as exc:
        shorts_run.fail(exc)
    except OSError as exc:
        shorts_run.fail(f"Cannot write the cleaned captions: {exc}. Check the folder and the free space")


if __name__ == "__main__":
    main()
