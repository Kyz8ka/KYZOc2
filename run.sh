#!/bin/sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$PROJECT_DIR"

PYTHON=${PYTHON:-python3}
VENV="$PROJECT_DIR/.venv"
VENV_PYTHON="$VENV/bin/python"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  printf 'Не найден %s. Установите Python 3 и python3-venv.\n' "$PYTHON" >&2
  exit 1
fi

if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  printf 'Нужен Python 3.10 или новее.\n' >&2
  exit 1
fi

if [ ! -x "$VENV_PYTHON" ]; then
  if ! "$PYTHON" -m venv "$VENV"; then
    printf 'Не удалось создать виртуальное окружение. На Debian установите пакет python3-venv и запустите скрипт снова.\n' >&2
    exit 1
  fi
fi

PIP_DISABLE_PIP_VERSION_CHECK=1 "$VENV_PYTHON" -m pip install -r requirements.txt

if [ -f server/data.json ] && ! "$VENV_PYTHON" -c '
import json
from pathlib import Path

path = Path("server/data.json")
try:
    data = json.loads(path.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    raise SystemExit(2)
if not isinstance(data, dict) or not isinstance(data.get("users"), dict):
    raise SystemExit(2)
'; then
  printf 'Не удалось прочитать server/data.json. Файл сохранён без изменений; проверьте его из SSH.\n' >&2
  exit 1
fi

if [ ! -f server/data.json ] || ! "$VENV_PYTHON" -c '
import json
from pathlib import Path

data = json.loads(Path("server/data.json").read_text(encoding="utf-8"))
raise SystemExit(0 if data["users"] else 1)
'; then
  printf 'Первый запуск: задайте пароль администратора kyzka.\n'
  "$VENV_PYTHON" -m server.passwd kyzka
fi

printf 'Панель запускается: http://127.0.0.1:4173\n'
printf 'Остановка: Ctrl+C. Для фоновой работы используйте systemd (инструкция в README.md).\n'
exec "$VENV_PYTHON" -m server
