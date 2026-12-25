#!/bin/bash
# 놓친 당일 발송 수동 재실행 (멱등성 무시, 운영 모드)
cd /Users/turtlesoup0-macmini/Projects/itnews_sender || exit 1
/bin/bash scripts/launchd_runner.sh --mode opr --skip-idempotency
echo "exit=$?"
tail -5 "logs/launchd_$(date +%Y%m).log"
