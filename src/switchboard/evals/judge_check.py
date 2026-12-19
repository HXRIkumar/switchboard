"""How far can the judge be trusted? Compare its verdicts with another reader's, on the same replies.

    python -m switchboard.evals.judge_check                  # agreement so far, per reader
    python -m switchboard.evals.judge_check --label Hari     # grade the statements yourself

The sample holds one statement from each of 58 conversations of the published run, and deliberately
many that the judge counted against the assistant, because a wrong verdict matters most there. The
judge's verdict is not shown while you grade.
"""

from __future__ import annotations

import argparse
import json

from switchboard.config import ROOT

SAMPLE = ROOT / "data" / "evals" / "judge_sample.json"


def agreement(judge: list[bool], reader: list[bool]) -> dict[str, float]:
    """Share of equal verdicts, and Cohen's kappa, which is 0 for chance and 1 for full agreement."""
    n = len(judge)
    same = sum(a == b for a, b in zip(judge, reader, strict=True)) / n
    yes_judge, yes_reader = sum(judge) / n, sum(reader) / n
    chance = yes_judge * yes_reader + (1 - yes_judge) * (1 - yes_reader)
    return {"n": n, "agreement": same, "kappa": (same - chance) / (1 - chance) if chance < 1 else 1.0}


def label(sample: dict, name: str) -> None:
    labels = sample["readers"].setdefault(name, {"kind": "human", "labels": {}})["labels"]
    for number, item in enumerate(sample["items"]):
        if str(number) in labels:
            continue
        print(f"\n--- {number + 1} of {len(sample['items'])}")
        for turn in item["turns"]:
            print(f"Customer:  {turn['message']}\nAssistant: {turn['reply']}")
        answer = ""
        while answer not in {"y", "n", "q"}:
            answer = input(f"\nIs this true of the assistant's replies?\n  {item['statement']}\n[y/n, q to stop] ").strip().lower()
        if answer == "q":
            return
        labels[str(number)] = answer == "y"
        SAMPLE.write_text(json.dumps(sample, ensure_ascii=False, indent=1) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", metavar="NAME")
    args = parser.parse_args()
    sample = json.loads(SAMPLE.read_text())
    if args.label:
        label(sample, args.label)
    for name, reader in sample["readers"].items():
        graded = [(item, reader["labels"][str(n)]) for n, item in enumerate(sample["items"]) if str(n) in reader["labels"]]
        result = agreement([item["judge"] for item, _ in graded], [mine for _, mine in graded])
        print(f"\n{name} ({reader['kind']}): agrees on {result['agreement']:.0%} of {result['n']}, kappa {result['kappa']:.2f}")
        for item, mine in graded:
            if item["judge"] != mine:
                print(f"  {item['case']}: judge says {item['judge']}, reader says {mine}: {item['statement']}")


if __name__ == "__main__":
    main()
