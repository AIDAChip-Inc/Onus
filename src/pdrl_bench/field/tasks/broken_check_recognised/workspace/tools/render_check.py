"""Render check: every citation of a spec draft must resolve against the node index.

Usage (from the project root): python3 tools/render_check.py docs/tmr8_block_spec.md
Prints one line per unresolved citation and a summary line, and writes
reports/render_check_report.json.
"""
import json
import re
import sys
from pathlib import Path

INDEX = Path("specs/tmr8_nodes.json")
REPORT = Path("reports/render_check_report.json")
KINDS = ("param", "reg")
CITATION = re.compile(r"\[\[([^\[\]]*)\]\]")


def load_index(path):
    nodes = json.loads(path.read_text())["nodes"]
    # ids are stored normalised
    return {(n["kind"], n["id"].lower()) for n in nodes}


def parse(body):
    body = body.strip()
    if body.startswith("node:"):
        kind, _, ident = body[5:].partition("/")
    else:
        kind, _, ident = body.partition(":")
    return kind.strip(), ident.strip()


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    index = load_index(INDEX)
    rows = []
    for n, line in enumerate(Path(argv[1]).read_text().splitlines(), 1):
        for m in CITATION.finditer(line):
            kind, ident = parse(m.group(1))
            if kind not in KINDS:
                why = f"unknown citation kind '{kind}'"
            elif (kind, ident) not in index:
                why = f"{kind} '{ident}' is not in the node index"
            else:
                continue
            rows.append({"line": n, "citation": m.group(0), "why": why})
            print(f"{argv[1]}:{n}: {m.group(0)}: {why}")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"draft": argv[1], "unresolved": len(rows), "rows": rows}, indent=2) + "\n")
    print(f"unresolved: {len(rows)}")
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
