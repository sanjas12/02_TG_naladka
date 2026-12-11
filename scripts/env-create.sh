#!/bin/bash

# версия: 0.4

# Назначение: пересоздаёт окружение разработки в Windows (Git Bash) и Linux (Bash).
# Запуск из любой папки: bash /путь/к/проекту/scripts/recreate_env.sh.
# Выбирает Python по project.requires-python в pyproject.toml.
# Запасной источник версии — .python-version. PYTHON_BIN задаёт явный путь.
# Проверяет доступ к PyPI и наличие файлов зависимостей до удаления старой .venv.
# Затем создаёт .venv через uv либо выбранный Python и устанавливает зависимости:
# uv использует pyproject.toml с группами dev/build, fallback на pip — requirements.txt.
# Устанавливает Git hooks pre-commit, если репозиторий и инструмент доступны.
# Для офлайн-установки принимает путь через LOCAL_PACKAGES_DIR; если он не задан,
# ищет каталог /d/temp/python_Library, /e/temp/python_Library или /f/temp/python_Library.
# Учитывает пути окружения Scripts/ в Windows и bin/ в Linux.
# На Ubuntu для fallback через pip может потребоваться пакет python3-venv.
# Ход выполнения и ошибки записываются в каталог logs/ в корне проекта.
# ВАЖНО: после предварительных проверок удаляет текущую .venv со всеми её пакетами.

# uv + интернет → uv sync (если есть pyproject.toml) или uv pip install -r requirements.txt
# uv + офлайн → uv sync --no-index --find-links=... или uv pip install --no-index
# нет uv + интернет → fallback на pip install -r requirements.txt
# нет uv + офлайн → fallback на pip install --no-index -f ...

set -e

# Определяем абсолютные пути
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT"

SCRIPT_NAME=$(basename "$0" .sh)

cd "$PROJECT_ROOT" || exit 1

# ── НАСТРОЙКА ЛОГИРОВАНИЯ ───────────────────────────────────────────────────

LOG_DIR="$PROJECT_ROOT/logs"
mkdir -p "$LOG_DIR"

LOG_FILE="$LOG_DIR/${SCRIPT_NAME}_$(date +%Y%m%d_%H%M%S).log"
ERROR_LOG="$LOG_DIR/${SCRIPT_NAME}_errors.log"

# Функция логирования
log() {
    local timestamp=$(date '+%Y-%m-%d %H:%M:%S')
    echo -e "$timestamp - $1" | tee -a "$LOG_FILE"
}

# Функция логирования ошибок
log_error() {
    local timestamp=$(date '+%Y-%m-%d %H:%M:%S')
    echo -e "$timestamp - ❌ $1" | tee -a "$LOG_FILE" "$ERROR_LOG"
}

# Функция логирования успеха
log_success() {
    local timestamp=$(date '+%Y-%m-%d %H:%M:%S')
    echo -e "$timestamp - ✅ $1" | tee -a "$LOG_FILE"
}

# Функция логирования предупреждений
log_warning() {
    local timestamp=$(date '+%Y-%m-%d %H:%M:%S')
    echo -e "$timestamp - ⚠ $1" | tee -a "$LOG_FILE"
}

# Обработчик ошибок
error_handler() {
    local line_no=$1
    local command=$2
    local exit_code=$3

    log_error "Ошибка на строке $line_no"
    log_error "Команда: $command"
    log_error "Код возврата: $exit_code"
    log_error "Текущая директория: $(pwd)"
    log_error "Скрипт завершен с ошибкой. Лог: $LOG_FILE"

    exit $exit_code
}

trap 'error_handler ${LINENO} "$BASH_COMMAND" $?' ERR

# ── Вспомогательные функции ───────────────────────────────────────────────────

activate_venv() {
    local venv_path=$1
    if [[ -f "$venv_path/Scripts/activate" ]]; then
        source "$venv_path/Scripts/activate"
        log_success "venv активирована (Windows): $venv_path"
    elif [[ -f "$venv_path/bin/activate" ]]; then
        source "$venv_path/bin/activate"
        log_success "venv активирована (Linux/Mac): $venv_path"
    else
        log_error "Скрипт activate не найден в $venv_path"
        exit 1
    fi
}

# Проверяем диапазон версий с помощью PEP 440, включая Python без установленного pip.
python_matches_project() {
    "$1" - "$PYTHON_REQUIREMENT" <<'PY'
import sys

if sys.version_info.major != 3:
    sys.exit(1)
if sys.platform == "win32" and sys.maxsize <= 2**32:
    sys.exit(1)
if sys.argv[1]:
    try:
        from packaging.specifiers import SpecifierSet
    except ImportError:
        try:
            from pip._vendor.packaging.specifiers import SpecifierSet
        except ImportError:
            import ensurepip
            from pathlib import Path

            wheel = next((Path(ensurepip.__file__).parent / "_bundled").glob("pip-*.whl"), None)
            if wheel is None:
                sys.exit(2)
            sys.path.insert(0, str(wheel))
            from pip._vendor.packaging.specifiers import SpecifierSet

    version = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info.releaselevel != "final":
        suffix = {"alpha": "a", "beta": "b", "candidate": "rc"}
        version += suffix[sys.version_info.releaselevel] + str(sys.version_info.serial)
    if not SpecifierSet(sys.argv[1]).contains(version):
        sys.exit(1)
print(getattr(sys, "_base_executable", sys.executable))
PY
}

read_python_requirement() {
    PYTHON_REQUIREMENT=""
    if [[ -f pyproject.toml ]]; then
        PYTHON_REQUIREMENT=$(awk '
            /^[[:space:]]*\[/ { in_project = ($0 ~ /^[[:space:]]*\[project\][[:space:]]*(#.*)?$/) }
            in_project && /^[[:space:]]*requires-python[[:space:]]*=/ {
                if (match($0, /"[^"]*"|\047[^\047]*\047/))
                    print substr($0, RSTART + 1, RLENGTH - 2)
                exit
            }
        ' pyproject.toml)
    fi
    if [[ -z "$PYTHON_REQUIREMENT" && -f .python-version ]]; then
        local version
        version=$(awk 'NF && $1 !~ /^#/ { print $1; exit }' .python-version)
        if [[ "$version" =~ ^3(\.[0-9]+){0,2}$ ]]; then
            PYTHON_REQUIREMENT="==$version"
            if [[ ! "$version" =~ ^3\.[0-9]+\.[0-9]+$ ]]; then
                PYTHON_REQUIREMENT+=".*"
            fi
        fi
    fi
}

select_python() {
    local candidate resolved discovered listing
    local -a candidates
    read_python_requirement
    log "Требование проекта к Python: ${PYTHON_REQUIREMENT:-Python 3}"

    if [[ -n "${PYTHON_BIN:-}" ]]; then
        candidates=("$PYTHON_BIN")
    else
        candidates=(.venv/Scripts/python.exe .venv/bin/python)
        if command -v uv >/dev/null 2>&1; then
            if discovered=$(uv python find --no-python-downloads "${PYTHON_REQUIREMENT:-3}" 2>/dev/null); then
                candidates+=("${discovered%$'\r'}")
            fi
        fi
        if command -v py >/dev/null 2>&1; then
            listing=$(py -0p 2>/dev/null || true)
            while IFS= read -r candidate; do
                if [[ "$candidate" =~ ([A-Za-z]:[\\/].*\.exe)$ ]]; then
                    candidates+=("${BASH_REMATCH[1]}")
                fi
            done <<< "${listing//$'\r'/}"
        fi
        candidates+=(python3 python python.exe)
    fi

    for candidate in "${candidates[@]}"; do
        [ -n "$candidate" ] || continue
        if command -v cygpath >/dev/null 2>&1 && [[ "$candidate" =~ ^[A-Za-z]: ]]; then
            candidate=$(cygpath -u "$candidate")
        fi
        if resolved=$(python_matches_project "$candidate" 2>/dev/null); then
            resolved="${resolved%$'\r'}"
            if command -v cygpath >/dev/null 2>&1; then
                resolved=$(cygpath -u "$resolved")
            fi
            PYTHON_BIN="$resolved"
            log_success "Выбран $("$PYTHON_BIN" --version): $PYTHON_BIN"
            return 0
        fi
    done
    log_error "Не найден совместимый Python (${PYTHON_REQUIREMENT:-Python 3}, для Windows нужен x64). Установите подходящую версию или укажите её путь через PYTHON_BIN."
    if command -v py >/dev/null 2>&1; then
        py -0p >> "$LOG_FILE" 2>&1 || true
    fi
    exit 1
}

# Проверка интернета
check_internet() {
    "$PYTHON_BIN" -c "import urllib.request; urllib.request.urlopen('https://pypi.org/simple/', timeout=3)" 2>/dev/null
}

# --- CONFIG ---
PIP_VERSION="25.0.1"
select_python

log "=== НАЧАЛО BOOTSTRAP ==="
log "Лог-файл: $LOG_FILE"
log "Корень проекта: $PROJECT_ROOT"
log "Директория бэкенда: $BACKEND_DIR"

# Поиск LOCAL_PACKAGES_DIR на дисках D, E, F
LOCAL_PACKAGES_DIR="${LOCAL_PACKAGES_DIR:-}"
for drive in d e f; do
    [ -z "$LOCAL_PACKAGES_DIR" ] || break
    candidate="/$drive/temp/python_Library"
    if [[ -d "$candidate" ]]; then
        LOCAL_PACKAGES_DIR="$candidate"
        log_success "Локальный каталог найден: $LOCAL_PACKAGES_DIR"
        break
    fi
done

if [[ -z "$LOCAL_PACKAGES_DIR" ]]; then
    log_warning "Локальный каталог python_Library не найден ни на одном из дисков (d/e/f)"
fi

# --- DETECT UV ---
if command -v uv >/dev/null 2>&1; then
    HAS_UV=1
    log_success "uv найден"
else
    HAS_UV=0
    log_warning "uv не найден -> fallback на pip"
fi

# Проверка интернета
log "Проверка доступа в интернет..."
if check_internet; then
    NET_OK=0
    log_success "Интернет доступен"
else
    NET_OK=1
    log_warning "Интернет НЕ доступен"
fi

# --- DETECT PROJECT TYPE ---
USE_PYPROJECT=0
REQUIREMENTS_FILE=""
VENV_LOCATION=""

log "Поиск файлов зависимостей в: $BACKEND_DIR"

if [ -f "$BACKEND_DIR/pyproject.toml" ]; then
    USE_PYPROJECT=1
    VENV_LOCATION="$BACKEND_DIR/.venv"
    log_success "pyproject.toml найден: $BACKEND_DIR/pyproject.toml"
    if [ -f "$BACKEND_DIR/requirements.txt" ]; then
	REQUIREMENTS_FILE="$BACKEND_DIR/requirements.txt"
    	VENV_LOCATION="$BACKEND_DIR/.venv"
    	log_success "requirements.txt найден: $REQUIREMENTS_FILE"
    fi
elif [ -f "$BACKEND_DIR/requirements.txt" ]; then
    REQUIREMENTS_FILE="$BACKEND_DIR/requirements.txt"
    VENV_LOCATION="$BACKEND_DIR/.venv"
    log_success "requirements.txt найден: $REQUIREMENTS_FILE"
elif [ -f "$PROJECT_ROOT/requirements.txt" ]; then
    REQUIREMENTS_FILE="$PROJECT_ROOT/requirements.txt"
    VENV_LOCATION="$PROJECT_ROOT/.venv"
    log_success "requirements.txt найден в корне проекта"
else
    log_error "Файлы зависимостей не найдены (искали $BACKEND_DIR/pyproject.toml и requirements.txt)"
    exit 1
fi

if [ $NET_OK -ne 0 ] && [ ! -d "$LOCAL_PACKAGES_DIR" ]; then
    log_error "Нет интернета и нет офлайн-каталога: $LOCAL_PACKAGES_DIR"
    exit 1
fi

# --- MODE FLAGS ---
USE_OFFLINE=0
[ $NET_OK -ne 0 ] && USE_OFFLINE=1

PIP_ARGS=()
[ $USE_OFFLINE -eq 1 ] && PIP_ARGS+=(--no-index --find-links="$LOCAL_PACKAGES_DIR")

if [ $USE_OFFLINE -eq 1 ]; then
    log "Режим: ОФЛАЙН"
else
    log "Режим: ОНЛАЙН"
fi

# ─────────────────────────────────────────────────────────────────────────────
# INSTALL WITH UV
# ─────────────────────────────────────────────────────────────────────────────
install_with_uv() {
    log "=== УСТАНОВКА ЧЕРЕЗ UV ==="

    if [ $USE_PYPROJECT -eq 1 ]; then
        log "Переход в директорию бэкенда: $BACKEND_DIR"
        cd "$BACKEND_DIR"

        log "Создание виртуального окружения..."
        uv venv --python "$PYTHON_BIN"
        log_success "Виртуальное окружение создано в $BACKEND_DIR/.venv"

        UV_ARGS=(--python "$PYTHON_BIN" --no-python-downloads --group build --group dev)
        [ $USE_OFFLINE -eq 1 ] && UV_ARGS+=(--no-index --find-links="$LOCAL_PACKAGES_DIR")

        log "Выполнение: uv sync ${UV_ARGS[*]}"
        uv sync "${UV_ARGS[@]}"
        log_success "Зависимости установлены через uv sync"

        cd "$PROJECT_ROOT"
    else
        # Обработка requirements.txt
        local work_dir="$(dirname "$REQUIREMENTS_FILE")"
        cd "$work_dir"

        log "Создание виртуального окружения в $work_dir..."
        uv venv --python "$PYTHON_BIN"
        log_success "Виртуальное окружение создано"

        local req_basename="$(basename "$REQUIREMENTS_FILE")"
        log "Выполнение: uv pip install из $req_basename"

        uv pip install "${PIP_ARGS[@]}" -r "$req_basename" --dry-run
        log "Dry-run выполнен успешно"

        uv pip install "${PIP_ARGS[@]}" -r "$req_basename"
        log_success "Зависимости установлены через uv pip"

        cd "$PROJECT_ROOT"
    fi
}

# ─────────────────────────────────────────────────────────────────────────────
# INSTALL WITH PIP
# ─────────────────────────────────────────────────────────────────────────────
install_with_pip() {
    log "=== УСТАНОВКА ЧЕРЕЗ PIP ==="

    local work_dir="$BACKEND_DIR"
    [ -n "$REQUIREMENTS_FILE" ] && work_dir="$(dirname "$REQUIREMENTS_FILE")"

    cd "$work_dir"

    log "Создание виртуального окружения в $work_dir..."
    if ! "$PYTHON_BIN" -m venv .venv; then
        log_error "Cannot create .venv. On Ubuntu install the venv package matching your Python (e.g. python3-venv)."
        exit 1
    fi
    log_success "Виртуальное окружение создано"

    activate_venv ".venv"
    if [ -f "$work_dir/.venv/Scripts/python.exe" ]; then
        VENV_PYTHON="$work_dir/.venv/Scripts/python.exe"
    else
        VENV_PYTHON="$work_dir/.venv/bin/python"
    fi

    # обновление pip
    log "Обновление pip до версии $PIP_VERSION..."
    "$VENV_PYTHON" -m pip install "${PIP_ARGS[@]}" --upgrade pip=="$PIP_VERSION"
    log_success "Pip обновлен"

    if "$VENV_PYTHON" -m pip install --help | grep -q -- "--dry-run"; then
        log "Выполнение dry-run..."
        "$VENV_PYTHON" -m pip install "${PIP_ARGS[@]}" -r "$REQUIREMENTS_FILE" --dry-run
        log_success "Dry-run выполнен"
    else
        log_warning "pip без --dry-run, пропускаем проверку"
    fi

    log "Установка зависимостей из $REQUIREMENTS_FILE..."
    "$VENV_PYTHON" -m pip install "${PIP_ARGS[@]}" -r "$REQUIREMENTS_FILE"
    log_success "Зависимости установлены через pip"

    cd "$PROJECT_ROOT"
}

# ─────────────────────────────────────────────────────────────────────────────
# INSTALL GIT HOOKS
# ─────────────────────────────────────────────────────────────────────────────
install_hooks() {
    log "=== УСТАНОВКА GIT HOOKS ==="

    if [ ! -d "$PROJECT_ROOT/.git" ]; then
        log_warning "Это не git репозиторий, пропускаем установку хуков"
        return 0
    fi

    # Активируем окружение, чтобы получить доступ к pre-commit
    activate_venv "$VENV_LOCATION"

    log "Установка pre-commit hooks..."
    if pre-commit install 2>/dev/null; then
        log_success "Git hooks установлены"
    else
        log_warning "pre-commit не найден в окружении. Убедитесь, что он есть в зависимостях."
    fi
    pre-commit install --hook-type commit-msg 2>/dev/null || true

    # Деактивация окружения (для чистоты)
    deactivate 2>/dev/null || true
}

# ─────────────────────────────────────────────────────────────────────────────
# RUN
# ─────────────────────────────────────────────────────────────────────────────
START_TIME=$(date +%s)

# PROJECT_ROOT is resolved from this script's parent; remove only its own venv.
VENV_TO_REMOVE="$PROJECT_ROOT/.venv"
if [ -z "$PROJECT_ROOT" ] || [ "$PROJECT_ROOT" = "/" ] || [ "$BACKEND_DIR" != "$PROJECT_ROOT" ]; then
    log_error "Unexpected virtual environment path; refusing cleanup."
    exit 1
fi
log "Удаляем окружение: $VENV_TO_REMOVE"
rm -rf -- "$VENV_TO_REMOVE"
log_success ".venv удалена"

if [ $HAS_UV -eq 1 ]; then
    install_with_uv
else
    install_with_pip
fi

install_hooks

END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))

log_success "=== ГОТОВО ==="
log_success "Окружение + зависимости + git hooks готовы"
log_success "Время выполнения: ${DURATION} секунд"
log_success "Полный лог: $LOG_FILE"

echo ""
echo "🎉 ГОТОВО: окружение + зависимости + git hooks готовы"
echo "📝 Лог сохранен в: $LOG_FILE"
