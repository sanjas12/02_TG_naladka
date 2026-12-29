import gzip
import logging
import os
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Union

import chardet
import pandas as pd
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
)

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import config.config as cfg  # noqa: E402
from model.basemodel import Model  # noqa: E402
from ui.graph_matplot import WindowGraph  # noqa: E402
from ui.main_window import MainWindowUI, MyGroupBox  # noqa: E402
from ui.plc_archive_window import PlkArchiveWindow  # noqa: E402

TIME_COLUMN_ALIASES = (
    cfg.DEFAULT_TIME,
    "timestamp",
    cfg.VEIK_EMP_TIME,
    cfg.VEIK_GIT_TIME,
)
TIMESTAMP_COUNTER_MODULUS = 65_536


def detect_archive_project(
    filepath: Optional[str], signal_names: Iterable[str], is_kol_1_2: bool = False
) -> str:
    """Определяет проект архива по заголовкам и, во вторую очередь, по пути."""
    normalized_signals = {str(name).strip().casefold() for name in signal_names}
    veik_signals = {
        cfg.VEIK_EMP_TIME.casefold(),
        cfg.VEIK_GIT_TIME.casefold(),
        cfg.VEIK_GIT_VOLTAGE.casefold(),
    }
    sarz_signals = {
        cfg.ANALYS_AIM.casefold(),
        cfg.GSM_A_CUR.casefold(),
        cfg.GSM_B_CUR.casefold(),
    }
    is_veik_qp = "dt" in normalized_signals and bool(
        normalized_signals
        & {
            "гит. напряжение",
            "гит. команда заряда",
            "нижний пуансон. усилие, н",
            "верхний пуансон. усилие, н",
        }
    )
    if normalized_signals & veik_signals or is_veik_qp:
        return "ВЭИК"
    rk_signal_count = sum(
        "рк нд" in name or "рк вд" in name or "см рк" in name
        for name in normalized_signals
    )
    if rk_signal_count >= 2:
        return "РК"
    if is_kol_1_2 or len(normalized_signals & sarz_signals) >= 2:
        return "САРЗ"

    path_parts = (
        {part.casefold() for part in Path(filepath).parts if part}
        if filepath
        else set()
    )
    if path_parts & {"veik", "вэик"}:
        return "ВЭИК"
    if path_parts & {"rk", "рк"}:
        return "РК"
    if path_parts & {"sarz", "сарз"}:
        return "САРЗ"
    return "Не определён"


def unwrap_timestamp_counter(series: pd.Series) -> pd.Series:
    """Разворачивает переполнения 16-битного счётчика timestamp."""
    numeric = pd.to_numeric(series, errors="coerce")
    if numeric.isna().any():
        return series

    raw_values = numeric.to_numpy(dtype=float, copy=True)
    values = raw_values.copy()
    offset = 0
    previous: Optional[float] = None
    overflow_threshold = TIMESTAMP_COUNTER_MODULUS / 2

    for index, raw_value in enumerate(raw_values):
        if previous is not None and previous - raw_value > overflow_threshold:
            offset += TIMESTAMP_COUNTER_MODULUS
        values[index] = raw_value + offset
        previous = raw_value

    result = pd.Series(values, index=series.index, name=series.name)
    if pd.api.types.is_integer_dtype(numeric.dtype):
        return result.astype("int64")
    return result


class FileHandler:
    """Обработчик работы с файлами данных"""

    def __init__(self, model: Model):
        self.model = model

    def open_files(self, parent_ui) -> bool:
        """Открывает диалог выбора файлов и сохраняет выбранные файлы в модель"""
        file_filters = [
            "Все поддерживаемые архивы (*.csv *.gz *.txt *.log)",
            "LOG Files (*.log)",
            "GZ Files (*.gz)",
            "CSV Files (*.csv)",
            "Text Files (*.txt)",
        ]

        filenames, selected_filter = QFileDialog.getOpenFileNames(
            parent_ui, caption="Выбор данных:", filter=";;".join(file_filters)
        )

        if not filenames:
            return False

        self.model.filenames = filenames
        self.model.first_filename = filenames[0]
        self.model.selected_filter_file = selected_filter
        return True

    def analyze_file(self, filepath: str) -> bool:
        """Анализирует параметры файла (кодировка, разделители и т.д.)"""
        try:
            if not os.path.isfile(filepath):
                raise FileNotFoundError(f"Файл не найден: {filepath}")

            # Определяем кодировку и параметры файла
            with self._open_file(filepath) as f:
                sample = f.read(20000)
                f.seek(0)
                second_row = f.readlines()[1]

            self._detect_file_params(sample, second_row)
            return True

        except Exception as e:
            logging.error(f"Ошибка анализа файла: {e}", exc_info=True)
            return False

    def _open_file(self, filepath: str):
        """Открывает файл с учетом сжатия"""
        return (
            gzip.open(filepath, "rb")
            if filepath.lower().endswith(".gz")
            else open(filepath, "rb")
        )

    def _detect_file_params(self, sample: bytes, second_row: bytes) -> None:
        """Определяет параметры файла из образца данных"""
        self.model.encoding = chardet.detect(sample).get("encoding")

        if not self.model.encoding:
            raise ValueError("Не удалось определить кодировку файла")

        sample_str = sample.decode(self.model.encoding, errors="ignore")
        second_row_str = second_row.decode(self.model.encoding)

        self.model.is_kol_1_2 = sample_str.startswith("Count=")
        header = sample_str.splitlines()[1 if self.model.is_kol_1_2 else 0]
        delimiter_scores = {
            delimiter: min(header.count(delimiter), second_row_str.count(delimiter))
            for delimiter in (";", "\t", ",")
        }
        self.model.delimiter = max(delimiter_scores, key=delimiter_scores.__getitem__)
        if delimiter_scores[self.model.delimiter] == 0:
            raise ValueError("Не удалось определить разделитель столбцов")

        # В QP запятая отделяет миллисекунды, а не дробную часть измерений.
        if (
            self.model.delimiter == ";"
            and header.split(";", 1)[0].strip().casefold() == "dt"
            and detect_archive_project(self.model.first_filename, header.split(";"))
            == "ВЭИК"
        ):
            second_row_str = second_row_str.partition(";")[2]
            self.model.decimal = "," if "," in second_row_str else "."
            return

        self.model.decimal = (
            "."
            if self.model.delimiter == ","
            or second_row_str.count(".") > second_row_str.count(",")
            else ","
        )

    def get_file_params(self) -> Dict[str, Union[str, bool, List[str], None]]:
        """Возвращает параметры текущего файла для использования в других классах"""
        return {
            "encoding": self.model.encoding,
            "delimiter": self.model.delimiter,
            "decimal": self.model.decimal,
            "is_kol_1_2": self.model.is_kol_1_2,
            "first_filename": self.model.first_filename,
            "filenames": self.model.filenames,
            "selected_filter": self.model.selected_filter_file,
            "archive_project": self.model.archive_project,
        }


class SignalManager:
    """Управление сигналами и их отображением в UI"""

    def __init__(self, model: Model, ui: MainWindowUI):
        self.model = model
        self.ui = ui

    def load_all_signals(self) -> bool:
        """Загружает все сигналы из первого файла"""
        try:
            if not self.model.encoding or not self.model.filenames:
                return False

            df_headers = self._read_file_headers()
            self._process_headers(df_headers)
            return True

        except Exception as e:
            logging.error(f"Ошибка загрузки сигналов: {e}", exc_info=True)
            return False

    def _read_file_headers(self) -> pd.DataFrame:
        """Читает заголовки из файла"""
        kwargs = {
            "encoding": self.model.encoding,
            "delimiter": self.model.delimiter,
            "nrows": 0,
        }

        if self.model.is_kol_1_2:
            kwargs["skiprows"] = 1

        # Ошибка возникает, если self.model.first_filename == None.
        # Проверьте, что имя файла не None перед вызовом read_csv:
        if not self.model.first_filename:
            raise ValueError("Файл не выбран")
        return pd.read_csv(self.model.first_filename, **kwargs)

    def _process_headers(self, df: pd.DataFrame) -> None:
        """Обрабатывает заголовки и определяет временные метки"""
        df = df.loc[:, ~df.columns.str.contains("^Unnamed")]
        self.model.dict_all_signals = {sig: i for i, sig in enumerate(df.columns, 1)}
        self.model.archive_project = detect_archive_project(
            self.model.first_filename,
            df.columns,
            self.model.is_kol_1_2,
        )

        headers_by_normalized_name = {
            str(column).strip().casefold(): str(column) for column in df.columns
        }
        time_signal = next(
            (
                headers_by_normalized_name[alias.casefold()]
                for alias in TIME_COLUMN_ALIASES
                if alias.casefold() in headers_by_normalized_name
            ),
            None,
        )
        if time_signal is None and self.model.archive_project == "ВЭИК":
            time_signal = headers_by_normalized_name.get("dt")
        self.model.time_signal = time_signal
        self.model.is_time = time_signal is not None
        self.model.is_ms = cfg.DEFAULT_MS in self.model.dict_all_signals
        self.model.has_veik_dual_time = (
            time_signal == cfg.VEIK_EMP_TIME
            and cfg.VEIK_GIT_TIME in self.model.dict_all_signals
            and cfg.VEIK_GIT_VOLTAGE in self.model.dict_all_signals
        )

        # В диаграмме ВЭИК время ГИТ — служебная ось только для напряжения заряда.
        # Не предлагать её оператору как самостоятельный измерительный сигнал.
        if self.model.has_veik_dual_time:
            self.model.dict_all_signals.pop(cfg.VEIK_GIT_TIME)

        if time_signal == cfg.DEFAULT_TIME and self.model.is_ms:
            self.model.dict_all_signals[cfg.COMBINED_TIME] = (
                len(self.model.dict_all_signals) + 1
            )


class PlotManager:
    """Управление построением графиков"""

    def __init__(self, model: Model, ui: MainWindowUI):
        self.model = model
        self.ui = ui

    def prepare_plot_data(self) -> bool:
        """Подготавливает данные для построения графиков.

        - Сбрасывает состояние модели данных.
        - Загружает выбранные сигналы.
        - Проверяет возможность анализа регулятора.
        - Обновляет прогресс-бар.

        Returns:
            bool: True, если данные успешно подготовлены, иначе False.
        """

        # self.model.clear_state()

        # Получаем выбранные сигналы
        selected_signals = self._get_signals_from_table(
            self.ui.gb_selected_signals.qtable_axe,
            self.model.dict_selected_signals,
        )

        # Если архивы не сожержат колонки "дата время" берем из Qtable_time
        self.model.time_signal = self.ui.gb_x_axe.qtable_axe.item(0, 1).text()

        if not selected_signals:
            self.ui.show_error("Не выбраны сигналы для построения графика")
            return False

        self.model.step = 1 if self.model.has_veik_dual_time else 10

        # Проверка, если среди выбранных сигналов есть дла АНАЛИЗА РЕГУлятора
        all_signals: List[str] = selected_signals + [self.model.time_signal]

        required_analysis_signals = {
            cfg.ANALYS_AIM,
            cfg.GSM_A_CUR,
            cfg.GSM_B_CUR,
        }
        self.model.ready_to_analysis = required_analysis_signals.issubset(all_signals)
        logging.info(
            "Данные для анализа регулятора %s",
            "доступны" if self.model.ready_to_analysis else "неполны",
        )

        # Запускаем прогресс-бар с количеством файлов
        self.ui.start_modal_progress(maximum=len(self.model.filenames))
        try:
            self.model.df = self._load_data(all_signals)
            self.model.ready_plot = True
        finally:
            self.ui.stop_modal_progress()

        return True

    def _get_signals_from_table(
        self, table: QTableWidget, signals_dict: Dict[str, int]
    ) -> List[str]:
        """Извлекает названия сигналов из QTableWidget и обновляет словарь {название: индекс}"""
        result: List[str] = []
        for row in range(table.rowCount()):
            idx_signal = table.item(row, 0)
            name_signal = table.item(row, 1)
            if idx_signal is not None and name_signal is not None:
                try:
                    index = int(idx_signal.text())
                    name_s = name_signal.text()
                    signals_dict[name_s] = index
                    # print(f"{index=} {name_s=}")
                    result.append(name_s)
                except ValueError:
                    # Если не удалось преобразовать в int, пропускаем
                    continue
        return result

    def _load_data(self, signals: List[str]) -> pd.DataFrame:
        """Загружает данные из файлов с использованием pandas"""
        usecols = signals.copy()
        if (
            cfg.VEIK_GIT_VOLTAGE in usecols
            and self.model.time_signal == cfg.VEIK_EMP_TIME
        ):
            usecols.append(cfg.VEIK_GIT_TIME)

        # если в архивах есть колонка миллисекунды,
        # то необходимо создать Время -> 'дата/время' + 'миллисекунды'
        if self.model.is_ms:
            usecols.extend([cfg.DEFAULT_TIME, cfg.DEFAULT_MS])
        else:
            time_signal = self.model.time_signal
            if time_signal is not None:
                usecols.append(time_signal)

        # print(f"{usecols=}")

        # Используем функцию для usecols, чтобы избежать проблем типизации в pandas-stubs
        usecols_set = set(usecols)
        read_kwargs = {
            "encoding": self.model.encoding,
            "sep": self.model.delimiter,
            "usecols": (lambda c, s=usecols_set: c in s),
            "skiprows": 1 if self.model.is_kol_1_2 else 0,
            "decimal": self.model.decimal,
        }

        # dfs = [pd.read_csv(file, **read_kwargs) for file in self.model.filenames]

        # if not dfs:
        #     return pd.DataFrame(columns=pd.Index(list(usecols_set)))

        # df = pd.concat(dfs, ignore_index=True)

        dfs = []
        # total_files = len(self.model.filenames)
        for i, file in enumerate(self.model.filenames, start=1):
            df_part = pd.read_csv(file, **read_kwargs)
            dfs.append(df_part)

            # обновляем прогресс
            self.ui.set_modal_progress(i)

        if not dfs:
            return pd.DataFrame(columns=pd.Index(list(usecols_set)))

        df = pd.concat(dfs, ignore_index=True)

        time_signal = self.model.time_signal
        if time_signal is not None and time_signal.strip().casefold() == "timestamp":
            df[time_signal] = unwrap_timestamp_counter(df[time_signal])

        elif (
            self.model.archive_project == "ВЭИК"
            and time_signal is not None
            and time_signal.strip().casefold() == "dt"
        ):
            df[time_signal] = pd.to_datetime(
                df[time_signal], format="%Y-%m-%d %H:%M:%S,%f", errors="coerce"
            )

        # создаем Обобщенное время
        if self.model.is_ms:
            df[cfg.COMBINED_TIME] = (
                df[cfg.DEFAULT_TIME].astype(str) + "," + df[cfg.DEFAULT_MS].astype(str)
            )

        return df


class MainLogic:
    """Основной класс логики приложения"""

    def __init__(self, ui: MainWindowUI):
        self.model = Model()
        self.ui = ui
        self.graph_window: Optional[WindowGraph] = None
        self.plk_archive_window: Optional[PlkArchiveWindow] = None

        self.file_handler = FileHandler(self.model)
        self.signal_manager = SignalManager(self.model, self.ui)
        self.plot_manager = PlotManager(self.model, self.ui)

        self._setup_connections()

    def _setup_connections(self) -> None:
        """Настраивает соединения сигналов и слотов"""

        # кнопка Open files
        self.ui.gb_signals.btn_first.clicked.connect(
            lambda: self.load_and_prepare_data()
        )
        self.ui.gb_signals.qtable_axe.archives_dropped.connect(
            self.load_and_prepare_data
        )

        # кнопка Построить графики
        self.ui.button_graph.clicked.connect(self.plot_graph)

        available = self.ui.gb_signals
        selected = self.ui.gb_selected_signals
        time_axis = self.ui.gb_x_axe
        groups = (available, selected, time_axis)
        manual_time: Dict[str, int] = {}

        def transfer(source, target, names):
            if source is time_axis and not time_axis.enable_second_btn:
                return
            if target is time_axis and not time_axis.enable_first_btn:
                return
            mappings = (
                self.model.dict_all_signals,
                self.model.dict_selected_signals,
                manual_time,
            )
            origin = mappings[groups.index(source)]
            destination = mappings[groups.index(target)]
            for name in names:
                if name in origin:
                    destination[name] = origin.pop(name)
            self._update_qtable(source, origin)
            self._update_qtable(target, destination)
            self._update_add_all_actions()

        by_table = {group.qtable_axe: group for group in groups}
        for group in groups:
            table = group.qtable_axe
            table.transferred.connect(
                lambda source, names, target=group: transfer(
                    by_table[source], target, names
                )
            )
            table.cellDoubleClicked.connect(
                lambda row, _, source=group: transfer(
                    source,
                    selected if source is available else available,
                    [source.qtable_axe.item(row, 1).text()],
                )
            )
        self.ui.action_analysis_sarz_gsm.toggled.connect(
            self.on_regulator_analysis_toggled
        )
        self.ui.action_analysis_plk_archives.triggered.connect(
            self.show_plk_archive_analysis
        )
        self.ui.action_add_all_veik_signals.triggered.connect(
            self.add_all_available_signals
        )
        self.ui.action_add_all_signals.triggered.connect(self.add_all_available_signals)

    def show_plk_archive_analysis(self) -> None:
        """Открывает сравнение архивов двух каналов PLC."""
        if self.plk_archive_window is None:
            self.plk_archive_window = PlkArchiveWindow(self.ui)
        self.plk_archive_window.show()
        self.plk_archive_window.raise_()
        self.plk_archive_window.activateWindow()

    def add_all_available_signals(self) -> None:
        """Добавляет все доступные измерительные сигналы в выбранные."""
        self.model.dict_selected_signals.update(self.model.dict_all_signals)
        self.model.dict_all_signals.clear()
        self._update_add_all_actions()
        self._update_qtable(
            self.ui.gb_selected_signals, self.model.dict_selected_signals
        )
        self._update_qtable(self.ui.gb_signals, self.model.dict_all_signals)

    def on_regulator_analysis_toggled(self, enabled: bool) -> None:
        """Добавляет или убирает сигналы анализа через пункт меню САРЗ Курская."""
        analysis_signals = (cfg.ANALYS_AIM, cfg.GSM_A_CUR, cfg.GSM_B_CUR)
        if enabled:
            for signal_name in analysis_signals:
                if signal_name in self.model.dict_all_signals:
                    self.add_signal(
                        self.ui.gb_selected_signals,
                        self.model.dict_selected_signals,
                        signal_name,
                    )
        else:
            for signal_name in analysis_signals:
                if signal_name in self.model.dict_selected_signals:
                    self.remove_signal(
                        self.ui.gb_selected_signals,
                        self.model.dict_selected_signals,
                        signal_name,
                    )

    def load_and_prepare_data(self, filenames: Optional[List[str]] = None) -> None:
        """Основной метод загрузки и подготовки данных"""
        try:
            self._clear_state()

            if filenames:
                self.model.filenames = filenames
                self.model.first_filename = filenames[0]
            elif not self.file_handler.open_files(self.ui):
                return

            if not self.file_handler.analyze_file(self.model.first_filename or ""):
                raise ValueError("Не удалось проанализировать файл")

            if not self.signal_manager.load_all_signals():
                raise ValueError("Не удалось загрузить сигналы")

            file_param = self.file_handler.get_file_params()
            file = file_param["first_filename"]
            delimiter = file_param["delimiter"]
            decimal = file_param["decimal"]
            is_kol_1_2 = file_param["is_kol_1_2"]
            archive_project = file_param["archive_project"]

            self.ui.ql_info.setText(
                f"Исходные файлы: {file} \n"
                f"Delimiter: {delimiter} Decimal: {decimal} "
                f"Кольский САРЗ 1,2 блок: {is_kol_1_2} "
                f"Проект: {archive_project}"
            )

            self._update_ui()

        except Exception as e:
            self._show_error(f"Ошибка: {str(e)}")
            logging.error(f"Ошибка подготовки данных: {e}", exc_info=True)

    def _clear_state(self) -> None:
        """Очищает состояние приложения"""
        self.model.clear_state()
        self.ui.ql_info.setText("")
        self.ui.button_graph.setEnabled(False)
        self._update_add_all_actions()
        analysis_action = self.ui.action_analysis_sarz_gsm
        analysis_action.setEnabled(False)
        was_blocked = analysis_action.blockSignals(True)
        analysis_action.setChecked(False)
        analysis_action.blockSignals(was_blocked)
        self.ui.gb_x_axe.enable_first_btn = False
        self.ui.gb_x_axe.enable_second_btn = False

        for group_box in (
            self.ui.gb_selected_signals,
            self.ui.gb_x_axe,
            self.ui.gb_signals,
        ):
            group_box.qtable_axe.setRowCount(0)

    def _update_ui(self) -> None:
        """
        1. Обновляет UI после загрузки данных
        2. Определяемся с данными для оси Времени
        3.
        """
        self._update_qtable(self.ui.gb_signals, self.model.dict_all_signals)
        self._setup_time_axis()
        self.ui.button_graph.setEnabled(True)
        self._update_add_all_actions()
        required_analysis_signals = {
            cfg.ANALYS_AIM,
            cfg.GSM_A_CUR,
            cfg.GSM_B_CUR,
        }
        available_signals = (
            self.model.dict_all_signals.keys() | self.model.dict_selected_signals.keys()
        )
        self.ui.action_analysis_sarz_gsm.setEnabled(
            required_analysis_signals.issubset(available_signals)
        )

    def _update_add_all_actions(self) -> None:
        """Обновляет доступность общих и проектных команд добавления сигналов."""
        has_available_signals = bool(self.model.dict_all_signals)
        self.ui.action_add_all_signals.setEnabled(has_available_signals)
        self.ui.action_add_all_veik_signals.setEnabled(
            (self.model.has_veik_dual_time or self.model.archive_project == "ВЭИК")
            and has_available_signals
        )

    def _update_qtable(
        self, group_box: MyGroupBox, dict_signals: Dict[str, int]
    ) -> None:
        """Обновляет Qtable таблицу сигналов"""
        group_box.qtable_axe.setRowCount(0)
        if not dict_signals:
            return
        for signal, idx in sorted(dict_signals.items(), key=lambda x: x[1]):
            row = group_box.qtable_axe.rowCount()
            group_box.qtable_axe.insertRow(row)
            group_box.qtable_axe.setItem(row, 0, QTableWidgetItem(str(idx)))
            item = QTableWidgetItem(signal)
            item.setToolTip(f"Название сигнала: {signal}")
            group_box.qtable_axe.setItem(row, 1, item)

        if group_box.filter_input:
            current_filter = group_box.filter_input.text()
            group_box._apply_filter(current_filter)

    def _setup_time_axis(self) -> None:
        """
        Настраивает ось времени в интерфейсе.

        Пошагово выполняет:
        1. Проверяет наличие данных для времени (self.model.is_time).
        Если данных нет — показывает ошибку и завершает работу.
        2. Очищает таблицу оси X.
        3. Выбирает сигнал времени:
        - cfg.COMBINED_TIME ('Время'), если данные в миллисекундах (self.model.is_ms) и время self.model.is_time
        - cfg.DEFAULT_TIME ('дата/время'), иначе.
        4. Проверяет наличие выбранного сигнала в модели (self.model.dict_all_signals).
        Если сигнала нет — показывает ошибку и завершает работу.
        5. Добавляет сигнал времени в таблицу оси X с индексом и названием.
        6. Удаляет сигнал времени из общего списка сигналов в модели.
        7. Обновляет таблицу сигналов (self._update_qtable).
        8. Устанавливает фокус на первую строку таблицы сигналов.
        """

        if not self.model.is_time:
            self._show_error(
                "Данные для времени не найдены.\nДобавьте источник времени самостоятельно"
            )
            self.ui.gb_x_axe.enable_first_btn = True
            self.ui.gb_x_axe.enable_second_btn = True
            return

        # Очищаем таблицу оси X перед добавлением
        self.ui.gb_x_axe.qtable_axe.setRowCount(0)

        # Определяем сигнал времени в зависимости от доступных данных
        if self.model.is_ms:
            time_signal = cfg.COMBINED_TIME
        else:
            time_signal = self.model.time_signal or cfg.DEFAULT_TIME
        self.model.time_signal = time_signal

        # # Проверяем, что сигнал времени существует в данных
        if time_signal not in self.model.dict_all_signals:
            self._show_error(f"Сигнал времени '{time_signal}' не найден в данных")
            return

        # Получаем индекс сигнала времени
        time_idx = self.model.dict_all_signals[time_signal]
        # print(f"{time_idx=}")

        # Добавляем сигнал времени в таблицу оси X
        row = self.ui.gb_x_axe.qtable_axe.rowCount()
        self.ui.gb_x_axe.qtable_axe.insertRow(row)

        self.ui.gb_x_axe.qtable_axe.setItem(row, 0, QTableWidgetItem(str(time_idx)))
        item = QTableWidgetItem(time_signal)
        item.setToolTip(f"Сигнал времени: {time_signal}")
        self.ui.gb_x_axe.qtable_axe.setItem(row, 1, item)

        # Удаляем сигнал времени из общего списка сигналов
        self.model.dict_all_signals.pop(time_signal, None)
        # del self.model.dict_all_signals[time_signal]

        # Обновляем таблицу сигналов
        self._update_qtable(self.ui.gb_signals, self.model.dict_all_signals)

        # Устанавливаем фокус на первый элемент в таблице сигналов
        if self.ui.gb_signals.qtable_axe.rowCount() > 0:
            self.ui.gb_signals.qtable_axe.selectRow(0)

    def add_signal(
        self,
        group_box: MyGroupBox,
        dict_signals: Dict[str, int],
        signal_name: Optional[str] = None,
    ) -> None:
        """Добавляет сигнал в указанную группу по названию сигнала
        или выбранному положению в таблице"""

        # Получаем данные сигнала  Определяем текущую строку
        if signal_name:
            if signal_name not in self.model.dict_all_signals:
                self.ui.show_error(f"Сигнал '{signal_name}' не найден в общем списке")
                return
            idx = self.model.dict_all_signals[signal_name]
            signal_text = signal_name
        else:
            current_row = self.ui.gb_signals.qtable_axe.currentRow()
            if current_row < 0:
                self.ui.show_error("Не выбраны сигналы для построения графика")
                return
            signal_text = self.ui.gb_signals.qtable_axe.item(current_row, 1).text()
            idx = int(self.ui.gb_signals.qtable_axe.item(current_row, 0).text())

        # Обновляем словари
        dict_signals[signal_text] = idx
        self.model.dict_all_signals.pop(signal_text, None)

        # Обновляем таблицы
        self._update_qtable(group_box, dict_signals)
        self._update_qtable(self.ui.gb_signals, self.model.dict_all_signals)
        self._update_add_all_actions()

        # self.ui.gb_signals.qtable_axe.selectRow(current_row)

    def remove_signal(
        self,
        group_box: MyGroupBox,
        dict_signals: Dict[str, int],
        signal_name: Optional[str] = None,
    ) -> None:
        """Удаляет сигнал из указанной группы"""

        # Определяем какой сигнал удалять
        if signal_name:
            # Удаляем по имени
            if signal_name not in dict_signals:
                self.ui.show_error(f"Сигнал '{signal_name}' не найден в группе")
                return
            signal_to_remove = signal_name
            idx = dict_signals[signal_name]

        else:
            # Удаляем по текущему выбору в таблице
            current_row = group_box.qtable_axe.currentRow()
            if current_row < 0:
                self.ui.show_error("Не выбраны сигналы для удаления")
                return

            signal_to_remove = group_box.qtable_axe.item(current_row, 1).text()
            idx = int(group_box.qtable_axe.item(current_row, 0).text())

        # Обновляем словари
        self.model.dict_all_signals[signal_to_remove] = idx
        dict_signals.pop(signal_to_remove, None)

        # Обновляем таблицы
        self._update_qtable(group_box, dict_signals)
        self._update_qtable(self.ui.gb_signals, self.model.dict_all_signals)
        self._update_add_all_actions()

        # # Восстанавливаем фокус (если удаляли по текущей строке)
        # if signal_name is None:
        #     current_row = group_box.qtable_axe.currentRow()
        #     new_row = max(0, current_row - 1) if group_box.qtable_axe.rowCount() > 0 else 0
        #     if new_row < group_box.qtable_axe.rowCount():
        #         group_box.qtable_axe.selectRow(new_row)

    def plot_graph(self) -> None:
        """Строит график на основе выбранных данных"""
        try:
            if not self.plot_manager.prepare_plot_data():
                self.ui.stop_modal_progress()
                return

            if not self.model.ready_plot:
                self.ui.stop_modal_progress()
                self._show_error("Данные для графика не подготовлены")
                return

            # Проверяем, что есть данные
            if self.model.df is None or self.model.df.empty:
                self.ui.stop_modal_progress()
                self._show_error("Нет данных для построения графика")
                return

            # Проверяем количество точек
            n_points = len(self.model.df)
            if n_points == 0:
                self.ui.stop_modal_progress()
                self._show_error("Нет точек для построения графика")
                return

            # self.ui.number_plot_point.setText(
            #     str(int(len(self.model.df) / self.model.step))
            # )

            graph_window = WindowGraph(
                self.model.df,
                selected_signals=list(self.model.dict_selected_signals.keys()),
                # time_signals=next(iter(self.model.dict_time_axe.items()))[0],
                time_signals=self.model.time_signal,
                step=self.model.step,
                filenames=self.model.filenames,
                enable_analys=self.model.ready_to_analysis,
                preserve_sampling_step=self.model.has_veik_dual_time,
            )

            self.graph_window = graph_window
            self.graph_window.show()

        finally:
            self.ui.stop_modal_progress()

    def _show_error(self, message: str) -> None:
        """Показывает сообщение об ошибке"""
        QMessageBox.critical(self.ui, "Ошибка", message)


def test_file_handker():
    model = Model()
    fh = FileHandler(model)

    test_gz_file = (
        r"tg-naladka\src\DATA_in\sarz\смол\step\ШУР11-2025-07-11_115842_1.csv.gz"
    )

    print("\n=== Тест GZ файла ===")
    if fh.analyze_file(test_gz_file):
        print("Файл успешно проанализирован!")
        print("Параметры файла:", fh.get_file_params())
    else:
        print("Ошибка при анализе файла")


def test_main_logic():

    app = QApplication(sys.argv)

    main_window = MainWindowUI("Тест Main Logic")
    MainLogic(main_window)

    main_window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    # --- Тест FileHandler класса ---
    # test_file_handker()

    # --- Тест MainLogic класса ---
    test_main_logic()
