#!/usr/bin/env python3
"""Probe every registered host. Exit code 1 if any host is down."""

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.apps import APPS  # noqa: E402
from core.health import probe, resolves  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma separated keys")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()

    keys = [k.strip() for k in args.only.split(",")] if args.only else list(APPS)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(probe, APPS[k][1]): k for k in keys if k in APPS}
        for future in concurrent.futures.as_completed(futures):
            key = futures[future]
            result = future.result()
            result["key"] = key
            result["name"] = APPS[key][0]
            result["dns"] = resolves(APPS[key][1])
            rows.append(result)

    rows.sort(key=lambda r: (r["ok"], r["key"]))
    dead = [r for r in rows if not r["ok"]]

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            mark = "OK  " if row["ok"] else "FAIL"
            print(f"{mark} {str(row['code']):<22} {row['ms']:>6}ms  dns={row['dns']!s:<5} {row['key']:<16} {row['name']}")
        print(f"\n{len(rows) - len(dead)}/{len(rows)} reachable")

    return 1 if dead else 0


if __name__ == "__main__":
    raise SystemExit(main())
