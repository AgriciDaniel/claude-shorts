#!/usr/bin/env python3
"""Apply corrections to the captions, so that nobody rewrites the transcript by hand.

Usage:
    clean_captions.py --run RUN_DIR
    clean_captions.py --transcript transcript.json [--corrections corrections.json] --output cleaned.json

corrections.json names each word by its number in captions[] and by its old text:
    {"remove": {"12": "um", "40": "so you know"}, "replace": {"57": ["costumer", "customer"]}}
When another word has that number, nothing is changed and the message says where the
old text is. "remove" may name several words in a row, "replace" takes one. In English,
the sounds um, uh, erm, uhm and hmm go without being listed. Words such as "like" or
"right" go only when they are listed. Times never change and the segments are copied
as they are.
Exit codes: 0 done, 1 failed or refused (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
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
EDGE = ".,!?;:\"'()\u2026\u201c\u201d\u2018\u2019"  # may differ between the old text and the transcript
SENTENCE_END = re.compile(r"[.?!]+(?=[\"'”’)\]]*$)")
# faster-whisper writes these languages without a space before each word.
NO_SPACE_LANGUAGES = {"zh", "ja", "th", "lo", "my", "yue"}
NO_SPACE_LETTERS = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u3040-\u30ff\u3400-\u9fff]")


def squash(text):
    """For comparing: as transcript.txt shows it, without spaces and capitals."""
    return "".join(CONTROL.sub(" ", BIDI.sub("", text)).split()).casefold()


def matching(texts, first, old):
    """How many words from number `first` on make up the old text. 0 when something else is there."""
    wanted, said = squash(old), ""
    for count, text in enumerate(texts[first:], 1):
        said += squash(text)
        if said == wanted or (len(said) >= len(wanted) and said.strip(EDGE) == wanted.strip(EDGE) != ""):
            return count
        if len(said) > len(wanted):
            break
    return 0


def read_corrections(data, texts):
    """Return (set of numbers to remove, {number: new text}), or refuse with every problem listed.

    Each entry names the old words too. A number that was counted wrong would change another word.
    """
    problems = [f'"{key}" is not known. Use "remove" and "replace"' for key in data if key not in ("remove", "replace")]
    remove, replace = set(), {}

    def entries(key, example):
        if isinstance(value := data.get(key, {}), dict):
            return value.items()
        problems.append(f'"{key}" must be an object such as {example}')
        return ()

    def find(what, number, old):
        """The word numbers that the entry means, or an empty range."""
        if not re.fullmatch(r"[0-9]{1,9}", number) or int(number) >= len(texts):
            problems.append(f"{what} {json.dumps(number)}: use a number from 0 to {len(texts) - 1}")
        elif not isinstance(old, str) or not squash(old):
            problems.append(f"{what} {number}: name the old words as they stand in transcript.txt")
        elif count := matching(texts, first := int(number), old):
            return range(first, first + count)
        else:
            near = sorted((i for i in range(len(texts)) if matching(texts, i, old)), key=lambda i: abs(i - first))[:3]
            where = f"The nearest: {', '.join(map(str, near))}" if near else "It is nowhere in the transcript"
            problems.append(f"{what} {number}: word {number} is {json.dumps(texts[first].strip(), ensure_ascii=False)}, "
                            f"not {json.dumps(old, ensure_ascii=False)}. {where}")
        return range(0)

    for number, old in entries("remove", '{"12": "um"}'):
        remove.update(find("remove", number, old))
    for number, pair in entries("replace", '{"57": ["costumer", "customer"]}'):
        if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[1], str):
            problems.append(f'replace {json.dumps(number)}: use ["old word", "new word"]')
            continue
        old, text = pair
        found = find("replace", number, old)
        if not found:
            continue
        if len(found) > 1:
            problems.append(f"replace {number}: {json.dumps(old, ensure_ascii=False)} is {len(found)} words. Correct each with its own number")
        elif not text.strip():
            problems.append(f'replace {number}: the new text is empty. To drop a word, list it in "remove"')
        elif CONTROL.search(text) or BIDI.search(text):
            problems.append(f"replace {number}: the new text has a line break or a hidden control character")
        elif len(text.strip()) > MAX_CHARS:
            problems.append(f"replace {number}: the new text has more than {MAX_CHARS} characters for one word")
        else:
            replace[int(number)] = text.strip()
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
            source, corrections = args.transcript, args.corrections
            output = shorts_run.claim_output(args.output, "clean_captions.py", filter(None, (source, corrections)))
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

        texts, language = [c["text"] for c in captions], data.get("language")
        listed, replace = read_corrections(read_json(corrections, "corrections file") if corrections else {}, texts)
        if len(listed) > len(captions) * MAX_REMOVED and not args.allow_large:
            raise RunError(f"The corrections remove {len(listed)} of {len(captions)} words, more than 30 percent. "
                           "Check the numbers, or add --allow-large if that is meant")
        fillers = set()
        if not language or language == "en":
            fillers = {i for i in range(len(texts)) if is_filler(texts, i)} - listed - replace.keys()
        if len(listed | fillers) == len(captions):
            raise RunError("No words would be left. Check the corrections")

        new = clean(texts, listed | fillers, replace, language)
        output.parent.mkdir(parents=True, exist_ok=True)
        shorts_run.save_result(output, "clean_captions.py", {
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
