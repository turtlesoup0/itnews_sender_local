#!/bin/bash
# launchd 실행용 래퍼 스크립트
# venv Python 대신 원본 Python 을 직접 실행하여 macOS TCC 권한 문제를 회피
# (venv/bin/python3 사용 시 pyvenv.cfg 읽기가 TCC에 의해 차단됨)
#
# [S5] launchd stdout/stderr 로그를 월별 파일로 자동 분리하고
#       3개월 초과 파일을 자동 정리한다. (plist 의 StandardErrorPath 는 제거됨)

PROJECT_DIR="/Users/turtlesoup0-macmini/Projects/itnews_sender"
# 기본: Python 3.12 + venv312 (requirements-local.txt 로 고정)
PYTHON_BIN="/Users/turtlesoup0-macmini/.local/share/uv/python/cpython-3.12.15-macos-aarch64-none/bin/python3.12"
SITE_PACKAGES="${PROJECT_DIR}/venv312/lib/python3.12/site-packages"
# 예비: 기본 환경을 불러오지 못할 때만 사용 (Homebrew Python 3.14 + venv314, 기본 환경과 설치 경로를 분리)
FALLBACK_PYTHON="/opt/homebrew/opt/python@3.14/bin/python3.14"
FALLBACK_SITE_PACKAGES="${PROJECT_DIR}/venv314/lib/python3.14/site-packages"
LOG_DIR="${PROJECT_DIR}/logs"

mkdir -p "${LOG_DIR}"

# --- S5: 월별 로그 분리 + 3개월 초과 prune --------------------------------
# 이 스크립트가 실행되는 시점의 연-월을 기준으로 단일 파일에 stdout+stderr append
# launchd StandardErrorPath 가 제거되므로, 이 리디렉션이 유일한 기록 경로다.
MONTH_TAG="$(date +%Y%m)"
MONTHLY_LOG="${LOG_DIR}/launchd_${MONTH_TAG}.log"

# 오래된 월간 파일 자동 정리 (90일 초과 = 3개월)
# 실패해도 발송은 계속 진행되어야 하므로 || true
find "${LOG_DIR}" -maxdepth 1 -type f -name 'launchd_20*.log' -mtime +90 -delete 2>/dev/null || true

# 이후 모든 출력을 월간 로그로 리디렉션
exec >>"${MONTHLY_LOG}" 2>&1

echo "===== $(date '+%Y-%m-%d %H:%M:%S %Z') launchd_runner start (args: $*) ====="

# --- .env 로드 (서버 재기동 후에도 동작하도록) -----------------------------
if [ -f "${PROJECT_DIR}/.env" ]; then
    # shellcheck disable=SC2046
    export $(grep -v '^#' "${PROJECT_DIR}/.env" | xargs)
fi

# 발송 전에 필요한 패키지가 모두 불러와지는지 확인하고, 안 되면 예비 환경으로 발송
if ! PYTHONPATH="${SITE_PACKAGES}" "${PYTHON_BIN}" -c \
    'import ssl, sqlite3, bs4, dateutil.parser, dotenv, fitz, playwright.async_api, pypdf, requests'; then
    echo "WARNING: Python 3.12 환경을 불러오지 못해 예비 환경(3.14)으로 실행합니다"
    PYTHON_BIN="${FALLBACK_PYTHON}"
    SITE_PACKAGES="${FALLBACK_SITE_PACKAGES}"
fi
echo "python: ${PYTHON_BIN}"

# site-packages를 PYTHONPATH에 추가
export PYTHONPATH="${SITE_PACKAGES}:${PROJECT_DIR}"
export TZ="Asia/Seoul"

cd "${PROJECT_DIR}" || exit 1

# 원본 Python 으로 직접 실행 (pyvenv.cfg 읽기를 회피)
exec "${PYTHON_BIN}" "${PROJECT_DIR}/run_daily.py" "$@"
