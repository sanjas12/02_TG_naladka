#!/usr/bin/env bash

# Версия: 0.2

# Сборка через cx_Freeze на Linux и Windows (Git Bash).
# ВНИМАНИЕ: перед сборкой каталог build/ полностью удаляется.
# Скрипт вычисляет номер Git-ревизии, временно записывает его в
# src/_revision.py и удаляется после успешной сборки

# bash scripts/build.sh                   — сборка из готовой .venv;
# bash scripts/build.sh --prepare         — подготовка dev + build через uv;
# bash scripts/build.sh --prepare-offline — подготовка только из кэша uv.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
cd -- "$PROJECT_ROOT"

BUILD_FILE="$PROJECT_ROOT/build.py"
BUILD_DIR="$PROJECT_ROOT/build"
REVISION_FILE="$PROJECT_ROOT/src/_revision.py"

if [[ ! -f "$BUILD_FILE" ]]; then
    echo "[ERROR] build.py не найден в $PROJECT_ROOT" >&2
    exit 1
fi

if (( $# > 1 )); then
    echo "Использование: bash scripts/build.sh [--prepare|--prepare-offline]" >&2
    exit 1
fi

PREPARE_MODE="${1:-}"

case "$PREPARE_MODE" in
    "")
        ;;
    --prepare|--prepare-offline)
        if ! command -v uv >/dev/null 2>&1; then
            echo "[ERROR] Для режима $PREPARE_MODE требуется uv." >&2
            exit 1
        fi

        export UV_LINK_MODE=copy
        UV_SYNC_ARGS=(sync --frozen --group dev --group build)

        if [[ "$PREPARE_MODE" == "--prepare-offline" ]]; then
            UV_SYNC_ARGS+=(--offline)
        fi

        echo "Подготовка dev + build ($PREPARE_MODE)..."
        if ! uv "${UV_SYNC_ARGS[@]}"; then
            echo "[ERROR] Не удалось подготовить зависимости." >&2
            exit 1
        fi
        ;;
    *)
        echo "[ERROR] Неизвестный параметр: $PREPARE_MODE" >&2
        echo "Использование: bash scripts/build.sh [--prepare|--prepare-offline]" >&2
        exit 1
        ;;
esac

case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
        PYTHON_EXE="$PROJECT_ROOT/.venv/Scripts/python.exe"
        ;;
    *)
        PYTHON_EXE="$PROJECT_ROOT/.venv/bin/python"
        ;;
esac

if [[ ! -x "$PYTHON_EXE" ]]; then
    echo "[ERROR] Не найден исполняемый Python: $PYTHON_EXE" >&2
    echo "Подготовь .venv или запусти скрипт с --prepare." >&2
    echo "Окружение .venv из Windows нужно пересоздать на Linux." >&2
    exit 1
fi

if ! "$PYTHON_EXE" -c "import cx_Freeze" >/dev/null 2>&1; then
    echo "[ERROR] cx-Freeze отсутствует или не может загрузиться." >&2
    echo "Онлайн: bash scripts/build.sh --prepare" >&2
    echo "Из кэша uv: bash scripts/build.sh --prepare-offline" >&2
    exit 1
fi

if [[ ! -d "$PROJECT_ROOT/src" ]]; then
    echo "[ERROR] Каталог src не найден." >&2
    exit 1
fi

# Не перезаписываем существующий файл ревизии.
if [[ -e "$REVISION_FILE" || -L "$REVISION_FILE" ]]; then
    echo "[ERROR] Уже существует $REVISION_FILE." >&2
    echo "Перед сборкой проверь и перемести этот файл." >&2
    exit 1
fi

cleanup_revision() {
    rm -f -- "$REVISION_FILE"
}
trap cleanup_revision EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if GIT_COUNT="$(git -C "$PROJECT_ROOT" rev-list --count HEAD 2>/dev/null)"; then
    echo "Git revision: rev${GIT_COUNT}"
else
    GIT_COUNT=0
    echo "Git недоступен, используется rev0"
fi

cat > "$REVISION_FILE" <<EOF
# Автогенерирован скриптом build.sh во время сборки.
__revision__ = "rev${GIT_COUNT}"
EOF

echo "Очистка предыдущей сборки..."
rm -rf -- "$BUILD_DIR"
mkdir -p -- "$BUILD_DIR"

echo "Сборка приложения..."
"$PYTHON_EXE" "$BUILD_FILE" build -q

cleanup_revision
trap - EXIT INT TERM

echo "Сборка завершена."
find "$BUILD_DIR" -type d -name "TG-Naladka-*" -print
