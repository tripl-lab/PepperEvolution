"""Blind grading of recorded utterances, to score speech recognisers against what was really said.

    python scripts/grade_utterances.py results/grading/transcribe2           # grade (resumes where you stopped)
    python scripts/grade_utterances.py results/grading/transcribe2 --score   # word errors per recogniser

The folder holds pack.jsonl, one clip per line: {"audio": path, "candidates": {name: text, ...}}.
Each clip is played, and the distinct candidate texts are shown in a shuffled order without their names,
so the grade can't lean towards any one recogniser. Answers go to refs.jsonl in the same folder.

At the prompt:
    1, 2, ...  the numbered text is exactly right
    any text   what was really said (typed in full)
    -          nothing was said (noise only, or not speech meant for Pepper)
    r          play again        s   skip this clip        q   save and stop

Everything stays in the folder given; results/ is git-ignored, because the clips are session recordings.
"""

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys


def words(text):
    return re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower()).split()


def edits(ref, hyp):
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[len(hyp)]


def load(folder):
    pack = [json.loads(line) for line in open(os.path.join(folder, "pack.jsonl"))]
    path = os.path.join(folder, "refs.jsonl")
    refs = {}
    if os.path.exists(path):
        for line in open(path):
            row = json.loads(line)
            refs[row["audio"]] = row
    return pack, refs, path


def play(audio):
    for player in ("pw-play", "paplay", "aplay"):
        if shutil.which(player):
            subprocess.run([player, audio], stderr=subprocess.DEVNULL)
            return
    print("  (no audio player found: pw-play, paplay or aplay)")


def grade(folder):
    pack, refs, path = load(folder)
    todo = [clip for clip in pack if clip["audio"] not in refs]
    print(f"{len(pack) - len(todo)} of {len(pack)} graded; {len(todo)} to go. q saves and stops.\n")
    with open(path, "a") as out:
        for n, clip in enumerate(todo, len(pack) - len(todo) + 1):
            texts = sorted({t.strip() for t in clip["candidates"].values() if t.strip()})
            random.shuffle(texts)
            print(f"[{n}/{len(pack)}] {clip.get('seconds', '?')} s")
            for i, text in enumerate(texts, 1):
                print(f"  {i}. {text}")
            if not texts:
                print("  (every recogniser heard nothing)")
            play(clip["audio"])
            while True:
                answer = input("  > ").strip()
                if answer == "r":
                    play(clip["audio"])
                    continue
                break
            if answer == "q":
                break
            if answer == "s":
                print()
                continue
            if answer == "-":
                ref = ""
            elif answer.isdigit() and 1 <= int(answer) <= len(texts):
                ref = texts[int(answer) - 1]
            else:
                ref = answer
            out.write(json.dumps({"audio": clip["audio"], "ref": ref}) + "\n")
            out.flush()
            print()
    print(f"Saved to {path}")


def score(folder):
    pack, refs, _ = load(folder)
    graded = [clip for clip in pack if clip["audio"] in refs]
    if not graded:
        sys.exit("Nothing graded yet.")
    names = list(graded[0]["candidates"])
    total = sum(len(words(refs[c["audio"]]["ref"])) for c in graded)
    silent = sum(not words(refs[c["audio"]]["ref"]) for c in graded)
    print(f"{len(graded)} clips graded, {total} words, {silent} with nothing said")
    for name in names:
        errs = [edits(words(refs[c["audio"]]["ref"]), words(c["candidates"].get(name))) for c in graded]
        exact = sum(e == 0 for e in errs)
        invented = sum(bool(words(c["candidates"].get(name))) for c in graded if not words(refs[c["audio"]]["ref"]))
        print(
            f"  {name:>9}: {100 * sum(errs) / max(total, 1):5.1f} % word errors ({sum(errs)}), "
            f"{exact} clips exactly right, text on {invented} of the {silent} with nothing said"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder")
    parser.add_argument("--score", action="store_true", help="print word errors per recogniser instead of grading")
    args = parser.parse_args()
    score(args.folder) if args.score else grade(args.folder)


if __name__ == "__main__":
    main()
