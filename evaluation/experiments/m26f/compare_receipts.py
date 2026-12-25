"""Compare two directories of receipts (for example the M25 verification's `after/` and the M26-F verification's `after/`) file by file, ignoring what a repeat run changes
(run ids, temporary paths, timings, order of lists of records). Prints one line per file: identical, or the paths that differ (capped), so a reviewer can read each difference.

    python evaluation/experiments/m26f/compare_receipts.py DIR_A DIR_B [OUT.json] [--wire]

--wire: for receipts of what was SENT to the model (requests, wire captures): the planning schema and the request hashes are dropped and prompt rule 12 (the one line M26-F adds to the
system prompt) is removed, so what remains is everything else that was sent: the catalogue, the state, the user's words. Identical after that means M26-F changed no payload except
by that one prompt line and the schema."""
import json
import re
import sys
from pathlib import Path

DROP = re.compile(r"(duration|elapsed|timing|latency|_ms$|_seconds$|^seconds$|wall|started|finished|timestamp|created|expires|digest|uuid|workspace_id|run_id|^id$|_id$|^ids$|pid|port|tmp)", re.I)
HEX = re.compile(r"\b[0-9a-f]{8,}\b")
PATH = re.compile(r"/(?:tmp|mnt|run|home)/[^\s\"',)]+")
TIME = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[^\s\"',)]*")


WIRE = "--wire" in sys.argv
RULE12 = re.compile(r"\n?12\. (?:Say why each plan column is in the dataset|For each plan column say why it is there)[^\n]*")


def norm(x):
    if isinstance(x, dict):
        return {k: norm(v) for k, v in sorted(x.items()) if not DROP.search(k) and not (WIRE and k in ("schema", "sha256", "payload_sha256"))}
    if isinstance(x, list):
        return sorted((norm(v) for v in x), key=lambda v: json.dumps(v, sort_keys=True, default=str))
    if isinstance(x, str):
        if WIRE:                                                      # the planning schema (a captured payload carries it as a line of its own) and prompt rule 12
            x = RULE12.sub("", "\n".join(line for line in x.split("\n") if not line.startswith('{"anyOf"')))
        return TIME.sub("<time>", PATH.sub("<path>", HEX.sub("<hex>", x)))
    if isinstance(x, float):
        return round(x, 6)
    return x


def diff(a, b, path="", out=None):
    out = [] if out is None else out
    if type(a) is not type(b):
        out.append(path or "/")
    elif isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}/{k}")
            else:
                diff(a[k], b[k], f"{path}/{k}", out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(f"{path}[len {len(a)} vs {len(b)}]")
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                diff(x, y, f"{path}[{i}]", out)
    elif a != b:
        out.append(path)
    return out


def main():
    args = [x for x in sys.argv[1:] if x != "--wire"]
    a, b = Path(args[0]), Path(args[1])
    report = {}
    for f in sorted(p.name for p in a.glob("*.json") if (b / p.name).exists()):
        try:
            x, y = norm(json.loads((a / f).read_text())), norm(json.loads((b / f).read_text()))
        except ValueError:
            report[f] = "not json"
            continue
        d = diff(x, y)
        report[f] = "identical" if not d else {"differs_at": d[:12], "n": len(d)}
        print(f"{f:40s} {'identical' if not d else str(len(d)) + ' differences, first: ' + ', '.join(d[:4])}")
    if len(args) > 2:
        Path(args[2]).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
