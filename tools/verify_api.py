#!/usr/bin/env python3
"""Classify hosts as appx / not-appx / dead, then optionally prune the registry."""

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
from core.apps import APPS  # noqa: E402
from core.health import probe, resolves  # noqa: E402

LOGIN = {
    "Auth-Key": "appxapi",
    "User-Id": "-2",
    "Authorization": "",
    "User_app_category": "",
    "Language": "en",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept-Encoding": "gzip, deflate",
    "User-Agent": "okhttp/4.9.1",
}

USABLE = {"appx"}


def url_for(host: str) -> str:
    return (host if host.startswith(("http://", "https://")) else "https://" + host).rstrip("/")


def classify(host: str) -> dict:
    verdict, detail = "dead", ""
    if not resolves(host):
        return {"host": host, "verdict": "no-dns", "detail": ""}

    result = probe(host)
    if not result["ok"]:
        return {"host": host, "verdict": "dead", "detail": str(result["code"])}

    try:
        response = requests.post(
            f"{url_for(host)}/post/userLogin",
            data={"email": "probe@example.com", "password": "probe1234"},
            headers=LOGIN,
            timeout=15,
        )
        kind = response.headers.get("content-type", "")
        if "json" not in kind:
            verdict, detail = "not-appx", kind.split(";")[0]
        else:
            body = response.json()
            keys = set(body) if isinstance(body, dict) else set()
            if keys & {"data", "status", "message"}:
                verdict = "appx"
            else:
                verdict, detail = "not-appx", "json without known keys"
    except json.JSONDecodeError:
        verdict, detail = "not-appx", "bad json"
    except Exception as error:
        verdict, detail = "not-appx", type(error).__name__

    return {"host": host, "verdict": verdict, "detail": detail}


def prune(bad_keys: set) -> int:
    target = ROOT / "core" / "apps.py"
    lines = target.read_text(encoding="utf-8").splitlines()
    kept = []
    removed = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('"') and ":" in stripped:
            key = stripped.split('"')[1]
            if key in bad_keys:
                removed += 1
                continue
        kept.append(line)
    target.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return removed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma separated keys")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    keys = [k.strip() for k in args.only.split(",")] if args.only else list(APPS)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(classify, APPS[k][1]): k for k in keys if k in APPS}
        for future in concurrent.futures.as_completed(futures):
            key = futures[future]
            row = future.result()
            row["key"] = key
            row["name"] = APPS[key][0]
            rows.append(row)

    rows.sort(key=lambda r: (r["verdict"] != "appx", r["key"]))
    bad = {r["key"] for r in rows if r["verdict"] not in USABLE}

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            mark = "PASS" if row["verdict"] == "appx" else "DROP"
            print(f"{mark} {row['verdict']:<9} {row['key']:<16} {row['name']:<26} {row['detail']}")
        print(f"\n{len(rows) - len(bad)}/{len(rows)} usable")

    if args.prune and bad:
        print(f"pruned {prune(bad)} entries from core/apps.py")

    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
