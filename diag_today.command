#!/bin/bash
cd /Users/turtlesoup0-macmini/Projects/itnews_sender || exit 1
set -a; [ -f .env ] && . ./.env; set +a
export PYTHONPATH="$PWD/venv312/lib/python3.12/site-packages:$PWD" TZ=Asia/Seoul
/Users/turtlesoup0-macmini/.local/share/uv/python/cpython-3.12.15-macos-aarch64-none/bin/python3.12 scripts/diag_download.py > logs/diag/run.out 2>&1
echo "diag exit=$?" >> logs/diag/run.out
exit
