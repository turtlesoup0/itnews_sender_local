#!/bin/bash
cd /Users/turtlesoup0-macmini/Projects/itnews_sender || exit 1
set -a; [ -f .env ] && . ./.env; set +a
export PYTHONPATH="$PWD/venv/lib/python3.9/site-packages:$PWD" TZ=Asia/Seoul
/Library/Developer/CommandLineTools/usr/bin/python3 scripts/diag_download.py > logs/diag/run.out 2>&1
echo "diag exit=$?" >> logs/diag/run.out
exit
