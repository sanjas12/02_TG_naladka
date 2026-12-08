import sys
import time
from typing import Callable, Dict, List, Optional, Union

from PyQt5.QtCore import QEvent, QMimeData, QObject, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QDrag, QKeyEvent
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAction,
    QApplication,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

import config.config as cfg
from _version import __revision__, __version__
from config.config import AxeName
from ui.shortcut_settings_dialog import ShortcutSettingsDialog
from ui.styles import MENU_BAR_STYLE

FuncType = Union[Callable[[], None], Callable[[QTableWidget, Dict[str, int]], None]]


class WorkerThread(QThread):
    """Поток для имитации длительной загрузки данных."""

    progress = pyqtSignal(int)
    finished = pyqtSignal()

    def run(self) -> None:
        total = 100
        for i in range(total + 1):
            time.sleep(0.03)  # имитация работы
            self.progress.emit(i)
        self.finished.emit()


class SignalTable(QTableWidget):
    transferred = pyqtSignal(object, list)
    archives_dropped = pyqtSignal(list)
    accept_archives = False

    def _archive_paths(self, event) -> List[str]:
        if not self.accept_archives:
            return []
        return [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
            and url.toLocalFile().lower().endswith((".csv", ".gz", ".txt", ".log"))
        ]

    def startDrag(self, supported_actions) -> None:  # noqa: N802
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("application/x-tg-signals", b"1")
        drag.setMimeData(mime)
        drag.exec_(Qt.CopyAction)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._archive_paths(event) or (
            isinstance(event.source(), SignalTable) and event.source() is not self
        ):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = self._archive_paths(event)
        if paths:
            self.archives_dropped.emit(paths)
            event.acceptProposedAction()
            return
        source = event.source()
        if isinstance(source, SignalTable) and source is not self:
            names = [
                item.text()
                for item in source.selectedItems()
                if item.column() == 1 and not source.isRowHidden(item.row())
            ]
            self.transferred.emit(source, names)
            event.acceptProposedAction()


class CreateTable:
    @staticmethod
    def create_table() -> SignalTable:
        table = SignalTable()
        table.setDragDropMode(QAbstractItemView.DragDrop)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setColumnCount(2)
        table.setColumnWidth(0, 1)
        horizontal_header = table.horizontalHeader()
        if horizontal_header is not None:
            horizontal_header.hide()
            horizontal_header.setStretchLastSection(True)
        vertical_header = table.verticalHeader()
        if vertical_header is not None:
            vertical_header.hide()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.resizeRowsToContents()
        return table


class MainWindowUI(QMainWindow):
    def __init__(self, version: str = f"{__version__}{__revision__}" or "Неизвестно"):
        super().__init__()
        self.progress_dialog: Optional[QProgressDialog] = None
        self.worker_thread: Optional[WorkerThread] = None
        self._version = version
        print(version)
        self.setup_ui(version)
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self)

    def setup_ui(self, version: str) -> None:
        self.setWindowTitle(version)

        # Меню
        self._setup_menu()

        # Группы
        self.gb_signals = MyGroupBox(
            title=AxeName.LIST_SIGNALS.value,
            name_first_button="Open files",
            enable_second_btn=False,
            enable_filter=True,
        )
        self.gb_selected_signals = MyGroupBox(title=AxeName.SELECTED_SIGNALS.value)
        self.gb_signals.qtable_axe.accept_archives = True
        self.gb_x_axe: MyGroupBox = MyGroupBox(
            title=AxeName.TIME_AXE.value,
            enable_first_btn=False,
            enable_second_btn=False,
        )

        # Первый горизонтальный слой
        first_layout = QHBoxLayout()
        for box in (
            self.gb_signals,
            self.gb_selected_signals,
            self.gb_x_axe,
        ):
            first_layout.addWidget(box)
        self.first_group = QGroupBox()
        self.first_group.setLayout(first_layout)

        # Второй слой
        self.ql_info = QLabel()
        second_layout = QHBoxLayout()
        second_layout.addWidget(self.ql_info)
        self.second_group = QGroupBox()
        self.second_group.setLayout(second_layout)

        # Третий слой
        self.button_graph = QPushButton("Построить графики")
        self.button_graph.setEnabled(False)
        third_layout = QGridLayout()
        third_layout.addWidget(QLabel(), 0, 1)
        third_layout.addWidget(QLabel(), 0, 2)
        third_layout.addWidget(QLabel(), 0, 3)
        third_layout.addWidget(self.button_graph, 0, 5)
        third_group = QGroupBox()
        third_group.setLayout(third_layout)

        # Главный слой
        main_layout = QVBoxLayout()
        main_layout.addWidget(self.first_group)
        main_layout.addWidget(self.second_group)
        main_layout.addWidget(third_group)
        wid = QWidget(self)
        wid.setLayout(main_layout)
        self.setCentralWidget(wid)

    def _setup_menu(self) -> None:
        menu_bar = self.menuBar()
        if menu_bar is None:
            raise RuntimeError("Не удалось создать строку меню")
        menu_bar.setStyleSheet(MENU_BAR_STYLE)

        # ── Файл ──────────────────────────────────────────────────────────────
        file_menu = self._add_menu(menu_bar, "Файл")

        self.action_open = QAction("Открыть", self)
        self.action_open.setShortcut("Ctrl+O")
        file_menu.addAction(self.action_open)

        file_menu.addSeparator()

        self.action_exit = QAction("Выход", self)
        self.action_exit.setShortcut("Ctrl+Q")
        self.action_exit.triggered.connect(self._close_window)
        file_menu.addAction(self.action_exit)

        # ── Анализ ────────────────────────────────────────────────────────────
        analysis_menu = self._add_menu(menu_bar, "Анализ")

        rk_kalina_4 = self._add_menu(analysis_menu, "РК Калина 4")

        self.action_analysis_rk_gsm = QAction("Анализ регулятора ГСМ", self)
        rk_kalina_4.addAction(self.action_analysis_rk_gsm)

        ##── Подменю САРЗ Курская ─────────────────────────────────────────────
        sarz_kuaes_menu = self._add_menu(analysis_menu, "САРЗ Курская")

        self.action_analysis_sarz_gsm = QAction("Анализ регулятора ГСМ", self)
        self.action_analysis_sarz_gsm.setCheckable(True)
        self.action_analysis_sarz_gsm.setEnabled(False)
        sarz_kuaes_menu.addAction(self.action_analysis_sarz_gsm)

        self.action_analysis_plk_archives = QAction("Анализ архивов PLC", self)
        self.action_analysis_plk_archives.setShortcut(cfg.PLC_ARCHIVE_SHORTCUT)
        sarz_kuaes_menu.addAction(self.action_analysis_plk_archives)

        ## “Тест” — это НЕ QAction, а логическая группа
        sarz_kuaes_menu.addSeparator()

        self.action_sarz_kuaes_test = QAction("Тест", self)
        self.action_sarz_kuaes_test.setEnabled(False)
        sarz_kuaes_menu.addAction(self.action_sarz_kuaes_test)

        # ── Быстрое добавление сигналов ────────────────────────────────────────────────────────────
        quick_add_signals_menu = self._add_menu(menu_bar, "Добавление сигналов")

        self.action_add_all_signals = QAction("Добавить все сигналы", self)
        self.action_add_all_signals.setShortcut(cfg.ADD_ALL_SIGNALS_SHORTCUT)
        self.action_add_all_signals.setShortcutContext(
            Qt.WidgetShortcut  # type: ignore[attr-defined]
        )
        self.action_add_all_signals.setEnabled(False)
        quick_add_signals_menu.addAction(self.action_add_all_signals)
        quick_add_signals_menu.addSeparator()

        ##── Подменю РК Калина 4 ─────────────────────────────────────────────
        rk_kalina4_menu = self._add_menu(quick_add_signals_menu, "РК Калина 4")

        self.nd = QAction("ND", self)
        rk_kalina4_menu.addAction(self.nd)

        self.vd = QAction("VD", self)
        rk_kalina4_menu.addAction(self.vd)

        veik_menu = self._add_menu(quick_add_signals_menu, "ВЭИК")
        self.action_add_all_veik_signals = QAction("Все сигналы", self)
        self.action_add_all_veik_signals.setEnabled(False)
        veik_menu.addAction(self.action_add_all_veik_signals)

        # ── Настройки ────────────────────────────────────────────────────────
        settings_menu = self._add_menu(menu_bar, "Настройки")

        self.action_shortcut_settings = QAction("Горячие клавиши…", self)
        self.action_shortcut_settings.triggered.connect(self._show_shortcut_settings)
        settings_menu.addAction(self.action_shortcut_settings)

        # ── О программе ───────────────────────────────────────────────────────
        about_menu = self._add_menu(menu_bar, "О программе")

        self.action_about = QAction("О программе", self)
        self.action_about.triggered.connect(self._show_about)
        about_menu.addAction(self.action_about)

    @staticmethod
    def _add_menu(parent: Union[QMenuBar, QMenu], title: str) -> QMenu:
        """Создаёт подменю и сужает Optional из PyQt-заглушек типов."""
        menu = parent.addMenu(title)
        if menu is None:
            raise RuntimeError(f"Не удалось создать меню: {title}")
        return menu

    def _close_window(self) -> None:
        """Закрывает главное окно без возврата bool в Qt-сигнал."""
        self.close()

    def _show_shortcut_settings(self) -> None:
        """Открывает окно переназначения горячих клавиш."""
        dialog = ShortcutSettingsDialog(
            self.action_analysis_plk_archives.shortcut().toString(),
            self.action_add_all_signals.shortcut().toString(),
            self,
        )
        if dialog.exec_() != QDialog.Accepted:
            return

        plc_shortcut = dialog.plc_shortcut()
        add_all_shortcut = dialog.add_all_shortcut()
        try:
            cfg.save_shortcuts(plc_shortcut, add_all_shortcut)
        except (OSError, ValueError) as error:
            QMessageBox.critical(
                self,
                "Ошибка сохранения настроек",
                f"Не удалось сохранить горячую клавишу:\n{error}",
            )
            return
        self.action_analysis_plk_archives.setShortcut(plc_shortcut)
        self.action_add_all_signals.setShortcut(add_all_shortcut)

    def _show_about(self) -> None:
        """Показывает диалог с информацией о программе."""
        QMessageBox.about(
            self,
            "О программе",
            f"<b>Версия:</b> {self._version}<br><br>"
            "Программа для анализа и визуализации сигналов.",
        )

    def eventFilter(  # noqa: N802
        self, watched: Optional[QObject], event: Optional[QEvent]
    ) -> bool:
        """Перехватывает глобальный хоткей PLC до активного поля ввода."""
        if (
            event is not None
            and event.type() == QEvent.KeyPress  # type: ignore[attr-defined]
            and isinstance(event, QKeyEvent)
            and not event.isAutoRepeat()
            and QApplication.activeModalWidget() is None
        ):
            shortcut = self.action_analysis_plk_archives.shortcut()
            pressed_key = event.key() | int(event.modifiers())
            if shortcut.count() == 1 and shortcut[0] == pressed_key:
                self.action_analysis_plk_archives.trigger()
                return True
            add_all_shortcut = self.action_add_all_signals.shortcut()
            if (
                not isinstance(watched, QLineEdit)
                and add_all_shortcut.count() == 1
                and add_all_shortcut[0] == pressed_key
            ):
                self.action_add_all_signals.trigger()
                return True
        return super().eventFilter(watched, event)

    # ================= Модальный прогресс ===================
    def start_modal_progress(
        self, title: str = "Загрузка данных…", maximum: int = 0
    ) -> None:
        self.progress_dialog = QProgressDialog(title, None, 0, maximum, self)
        self.progress_dialog.setWindowTitle("Пожалуйста, подождите")
        self.progress_dialog.setWindowModality(
            Qt.ApplicationModal  # type: ignore[attr-defined]
        )
        self.progress_dialog.setCancelButton(None)
        self.progress_dialog.setMinimumWidth(500)
        self.progress_dialog.show()

    def set_modal_progress(self, value: int) -> None:
        if self.progress_dialog:
            self.progress_dialog.setValue(value)
            QApplication.processEvents()

    def stop_modal_progress(self) -> None:
        if self.progress_dialog:
            self.progress_dialog.close()
            self.progress_dialog = None

    def dialog_box(self, text: str) -> None:
        QMessageBox.information(self, "TG_info", text, QMessageBox.StandardButton.Ok)

    def show_error(self, message: str) -> None:
        """Показывает сообщение об ошибке"""
        QMessageBox.critical(self, "Ошибка", message)


class MyGroupBox(QGroupBox):
    """
    Кастомный QGroupBox с кнопками добавления и удаления.

    Аргументы:
        title (str, optional): Заголовок группы. Defaults to None.
        name_first_button (str, optional): Текст первой кнопки. Defaults to "Add to Axe".
        name_second_button (str, optional): Текст второй кнопки. Defaults to "Remove from Axe".
        enable_first_btn (bool, optional): Включена ли первая кнопка. Defaults to True.
        enable_second_btn (bool, optional): Включена ли вторая кнопка. Defaults to True.
    """

    def __init__(
        self,
        title: Optional[str] = None,
        name_first_button: str = "Add to Axe",
        name_second_button: str = "Remove from Axe",
        enable_first_btn: bool = True,
        enable_second_btn: bool = True,
        enable_filter: bool = False,
    ):
        super().__init__(title)
        self.dict_axe: Dict[str, int] = {}
        self.qtable_axe = CreateTable.create_table()

        self.filter_input: Optional[QLineEdit] = None
        if enable_filter:
            self.filter_input = QLineEdit()
            self.filter_input.setPlaceholderText("Фильтр по имени...")
            self.filter_input.setClearButtonEnabled(True)
            self.filter_input.textChanged.connect(self._apply_filter)

        # Сохраняем исходные состояния
        self._enable_first_btn = enable_first_btn
        self._enable_second_btn = enable_second_btn

        self.btn_first = self._create_button(name_first_button, enable_first_btn)
        self.btn_second = self._create_button(name_second_button, enable_second_btn)
        layout = QVBoxLayout()
        if self.filter_input:
            layout.addWidget(self.filter_input)
        layout.addWidget(self.qtable_axe)
        if enable_filter:
            layout.addWidget(self.btn_first)
        else:
            self.btn_first.hide()
        self.btn_second.hide()
        self.setLayout(layout)

    def _create_button(self, name: str, is_enabled: bool) -> QPushButton:
        """Создает кнопку с заданным текстом и состоянием."""
        btn = QPushButton(name)
        btn.setVisible(is_enabled)
        return btn

    # Свойства для управления видимостью кнопок
    @property
    def enable_first_btn(self) -> bool:
        return self._enable_first_btn

    @enable_first_btn.setter
    def enable_first_btn(self, value: bool) -> None:
        self._enable_first_btn = value

    @property
    def enable_second_btn(self) -> bool:
        return self._enable_second_btn

    @enable_second_btn.setter
    def enable_second_btn(self, value: bool) -> None:
        self._enable_second_btn = value

    def add_func_to_btn(self, btn: QPushButton, func: Callable[[], None]) -> None:
        """Добавляет функцию к кнопке."""
        btn.clicked.connect(lambda: func())  # type: ignore[operator]

    def _apply_filter(self, text: str) -> None:
        """Фильтрует строки таблицы по имени сигнала."""
        text = text.lower()
        for row in range(self.qtable_axe.rowCount()):
            item = self.qtable_axe.item(row, 1)
            if item and text in item.text().lower():
                self.qtable_axe.setRowHidden(row, False)
            else:
                self.qtable_axe.setRowHidden(row, True)


# Для тестирования групп выбора сигналов
class TestMyGroupBox(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("My App")

        self.layout = QHBoxLayout()

        self.gb_selected_signals = MyGroupBox("Выбранные сигналы")
        self.gb_x_axe = MyGroupBox("X Axe")
        self.gb_x_axe.enable_first_btn = False
        for box in [self.gb_selected_signals, self.gb_x_axe]:
            self.layout.addWidget(box)
        container = QWidget()
        container.setLayout(self.layout)
        self.setCentralWidget(container)

    def test(self, text: str) -> None:
        print(text)


if __name__ == "__main__":
    app = QApplication(sys.argv)

    # для тестирования главного окна
    main_window = MainWindowUI()

    def test(text: str) -> None:
        print(text + "  some text")

    def disable_button(gb: MyGroupBox) -> None:
        gb.enable_first_btn = True

    main_window.gb_selected_signals.add_func_to_btn(
        main_window.gb_selected_signals.btn_first,
        lambda: test("add selected signal"),
    )
    main_window.gb_selected_signals.add_func_to_btn(
        main_window.gb_selected_signals.btn_second,
        lambda: test("remove selected signal"),
    )
    main_window.gb_signals.add_func_to_btn(
        main_window.gb_signals.btn_first,
        lambda: disable_button(main_window.gb_x_axe),
    )

    main_window.show()
    app.exec()
