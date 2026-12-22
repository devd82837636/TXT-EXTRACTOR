#!/usr/bin/env python3
"""List hosts that serve content without auth. Usage: python tools/free_probe.py --course 1234"""

import argparse
import concurrent.futures
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.apps import APPS  # noqa: E402
from core.health import free_probe  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--course", required=True)
    parser.add_argument("--only")
    args = parser.parse_args()

    keys = [k.strip() for k in args.only.split(",")] if args.only else list(APPS)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(free_probe, APPS[k][1], args.course): k for k in keys if k in APPS}
        for future in concurrent.futures.as_completed(futures):
            key = futures[future]
            row = future.result()
            row["key"] = key
            rows.append(row)

    rows.sort(key=lambda r: (r["verdict"] != "open", r["key"]))
    for row in rows:
        print(f"{row['verdict']:<9} {row['key']:<16} {row['host']:<42} {row['detail']}")
    print(f"\nopen: {sum(1 for r in rows if r['verdict'] == 'open')}/{len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
