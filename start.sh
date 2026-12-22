#!/usr/bin/env bash
set -euo pipefail
pip install --upgrade pip
pip install -r requirements.txt
exec python bot.py
