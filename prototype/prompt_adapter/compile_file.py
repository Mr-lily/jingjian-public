"""Compile a local JSON request without using a model or network."""
import argparse
import json
import sys
from pathlib import Path

from prompt_adapter import compile_prompt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="UTF-8 JSON: request object or sample wrapper")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.file.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Cannot read input: {exc}", file=sys.stderr)
        return 2
    if isinstance(payload, dict) and "request" in payload:
        payload = payload["request"]
    result = compile_prompt(payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result["state"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
