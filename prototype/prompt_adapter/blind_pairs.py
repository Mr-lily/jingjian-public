"""Prepare anonymous text pairs, with a separate key for the facilitator."""

import argparse
import json
import random
from pathlib import Path

from prompt_adapter import compile_prompt


def pairs(seed):
    rng = random.Random(seed)
    paper = []
    key = {}
    for path in sorted(Path(__file__).with_name("fixtures").glob("*.json")):
        sample = json.loads(path.read_text("utf8"))
        request = sample["request"]
        compiled = compile_prompt(request)
        if compiled["state"] == "blocked":
            raise ValueError(compiled["fallback_reason"])
        new = rng.choice(["甲", "乙"])
        old = "甲" if new == "乙" else "乙"
        key[path.stem] = new
        paper.append(
            dict(
                case=path.stem,
                brief=request["scenes"],
                materials=[
                    {k: a[k] for k in ("asset_id", "summary", "duration_ms")}
                    for a in request["asset_manifest"]
                ],
                options={
                    k: compiled["prompt_text"] if k == new else sample["old_prompt"]
                    for k in ("甲", "乙")
                },
            )
        )
    rng.shuffle(paper)
    return paper, key


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("seed", type=int)
    cli.add_argument("--key", action="store_true")
    args = cli.parse_args()
    paper, key = pairs(args.seed)
    print(json.dumps(key if args.key else paper, ensure_ascii=False, indent=2))
