# Порт TG-Naladka на Rust

База для сравнения — Python 0.6.0, коммит `8aca379`. Rust-код собирается отдельно.

## Первый запуск из исходников на Windows

Понадобятся 64-битная Windows, Git for Windows и Rustup. Git Bash входит в
Git for Windows. Для установки Rustup и инструментов Rust нужен интернет.
Python и виртуальное окружение для этой сборки не требуются.

### Подготовка нового компьютера

Если Rustup ещё не установлен, выполни прямо в Git Bash:

   ```bash
   winget.exe install --id Rustlang.Rustup --exact
   ```

Для этой команды нужен Windows Package Manager (`winget.exe`). После установки
открой новое окно Git Bash. Если Cargo не найден, добавь каталог Rustup в PATH
текущего окна и повтори проверку:

```bash
export PATH="$(cygpath -u "$USERPROFILE")/.cargo/bin:$PATH"
command -v cargo
```

Один раз скачай GNU-инструментарий. Rustup управляет установленными версиями
инструментов. В состав инструментария входят компилятор Rust и Cargo.

```bash
rustup toolchain install stable-x86_64-pc-windows-gnu --profile minimal
cargo +stable-x86_64-pc-windows-gnu --version
```

### Запуск, тесты и сборка

В Git Bash перейди в корень репозитория. Если репозиторий лежит в другом месте,
подставь свой путь. Проверь, что активна ветка `rust` и доступен манифест проекта.

```bash
cd /d/My_work/Python/02_TG_naladka
git branch --show-current
ls rust/Cargo.toml
```

Следующие команды запускают программу из исходников, прогоняют тесты,
собирают оптимизированный EXE и проверяют его запуск.
Cargo вызывается напрямую, без `source`.

```bash
cargo +stable-x86_64-pc-windows-gnu run --locked --offline --manifest-path rust/Cargo.toml -- --version
cargo +stable-x86_64-pc-windows-gnu test --locked --offline --manifest-path rust/Cargo.toml
cargo +stable-x86_64-pc-windows-gnu build --release --locked --offline --manifest-path rust/Cargo.toml
./rust/target/release/tg-naladka.exe --version
```

Готовый EXE находится в `rust/target/release/`. Последняя команда должна
вывести `TG-Naladka 0.6.0 (Rust)`.
Эти команды проверены на машине разработки. Совместимость с Windows 7 требует
отдельной целевой сборки и проверки запуска.

### Графическое окно Windows

Команда сборки выше создаёт также `rust/target/release/tg-naladka-gui.exe`.
Его можно открыть двойным щелчком. Вставь путь к числовому CSV или LOG и нажми
«Открыть архив». В нижнем поле появятся колонки, число отсчётов и границы
временной шкалы. Поддерживаются UTF-8, разделители запятая, точка с запятой
и табуляция, а также числовая ось `timestamp` или `time`.
Выбор сигналов и построение графиков ещё предстоит перенести.

Для замера чтения из консоли запусти
`./rust/target/release/tg-naladka.exe inspect-archive "путь к файлу.csv"`.
`load_ms` включает открытие файла, его разбор и восстановление временной шкалы.
Для сравнения с Python измеряй те же операции на одном файле и одной машине.

Для проверки на 64-битной Windows 7 собери отдельный EXE с Rust 1.77.2.
Первой команде нужен интернет. Остальные команды выполняются из корня репозитория.

```bash
rustup toolchain install 1.77.2-x86_64-pc-windows-gnu --profile minimal
legacy_sysroot="$(rustc +1.77.2-x86_64-pc-windows-gnu --print sysroot)"
legacy_bin="$legacy_sysroot/lib/rustlib/x86_64-pc-windows-gnu/bin/self-contained"
RUSTFLAGS="-C link-arg=-B$legacy_bin/" cargo +1.77.2-x86_64-pc-windows-gnu build \
  --release --locked --offline --manifest-path rust/Cargo.toml \
  --target-dir rust/target/win7 --bin tg-naladka-gui
```

Файл для проверки находится в `rust/target/win7/release/tg-naladka-gui.exe`.
Сборка проверена на машине разработки. Запуск на Windows 7 ещё не подтверждён.

`Cargo.toml` описывает проект, а `Cargo.lock` фиксирует версии зависимостей.
`--locked` проверяет, что Cargo может собрать проект с этим файлом блокировки.
`--release` включает оптимизации, а `--` в команде `cargo run` отделяет
параметры Cargo от аргументов программы.

### Сборка без интернета

После установки инструментария текущий проект собирается с `--offline`,
поскольку у него пока нет внешних Rust-зависимостей. Если они появятся,
загрузи их заранее на машине с интернетом:

```bash
cargo +stable-x86_64-pc-windows-gnu fetch --locked --manifest-path rust/Cargo.toml
```

К моменту офлайн-сборки на целевой машине должны быть установлены тот же
инструментарий и заполнен кэш Cargo с зависимостями из `Cargo.lock`.

В Rust-библиотеке также реализовано сопоставление событий двух каналов PLC
по сообщению, значению и допуску времени. Оно принимает уже разобранные события
и возвращает пары и расхождения. Загрузка PLC-архивов и окно анализа пока
остаются в Python-версии.

Условия готовности порта:

- Подтвердить запуск EXE и пробного графического окна на Windows 7.
- Сверить чтение CSV, GZ, TXT и LOG, распознавание САРЗ, ВЭИК и РК, временные оси
  и импорт нескольких файлов на одних и тех же примерах.
- Перенести выбор сигналов, настройки и горячие клавиши, несколько осей Y,
  маркеры, масштабирование, измерение Δt и ΔY, экспорт графиков.
- Сверить синхронизацию и сопоставление событий двух каналов PLC.
- Сверить обнаружение скачков, оценки ГСМ, постоянные времени и PDF-отчёты.
- Проверить сборку офлайн и сравнить время открытия и расход памяти на больших архивах.
