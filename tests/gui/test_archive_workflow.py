from types import SimpleNamespace

import matplotlib.dates as mdates
import pytest
from matplotlib.backend_bases import MouseButton
from PyQt5.QtWidgets import QApplication

import ui.plc_archive_window as archive
from ui.shortcut_settings_dialog import ShortcutSettingsDialog


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    directories = {}
    for channel in (1, 2):
        directory = tmp_path / str(channel)
        directory.mkdir()
        directories[channel] = directory
        rows = [
            ("000", archive.LEADING_CHANNEL_SIGNAL, "Акт"),
            ("020", archive.WORK_MODE_SIGNAL, "Пуск"),
            ("030", archive.ERROR_CODE_SIGNAL, "8192"),
            ("050", "Общее событие", "Акт"),
            ("050", f"Событие {channel}", "Пас"),
            ("100", archive.ERROR_CODE_SIGNAL, "0"),
        ]
        content = "Дата/Время;Сообщение;Значение\n" + "".join(
            f"2026-08-24 10:23:31,{ms};{message};{value}\n"
            for ms, message, value in rows
        )
        (directory / "archive.csv").write_bytes(content.encode("cp1251"))
    monkeypatch.setattr(archive, "PLC_CHANNEL_DIRECTORIES", directories)
    view = archive.PlkArchiveWindow()
    yield view
    view.close()
    app.processEvents()


def test_cursor_selects_both_channels_after_zoom(window):
    axis = window._event_axis
    moment = mdates.date2num(window.channel_1[3].timestamp)
    axis.set_xlim(moment - 0.1 / 86400, moment + 0.1 / 86400)
    window._on_view_changed(None)
    click = SimpleNamespace(button=MouseButton.LEFT, inaxes=axis, xdata=moment)
    window._on_event_cursor_press(click)
    window._on_event_cursor_release(click)
    rows = window.event_table.selectionModel().selectedRows()
    assert len(rows) == 4
    assert {window.event_table.item(i.row(), 1).text() for i in rows} == {"1", "2"}
    assert len(window._event_cursor_lines) == 3
    assert len(axis.get_xticks()) == 11


def test_measure_interval_and_clear(window):
    axis = window._event_axis
    window.measurement_button.setChecked(True)
    for event in (window.channel_1[0], window.channel_1[-1]):
        x = mdates.date2num(event.timestamp)
        window._on_measurement_click(
            SimpleNamespace(
                button=MouseButton.LEFT,
                inaxes=axis,
                xdata=x,
                x=axis.transData.transform((x, 0))[0],
            )
        )
    assert len(window._measurement_points) == 2
    assert "0.100" in window.measurement_status.text()
    window.clear_measurement_button.click()
    assert not window._measurement_artists


def test_display_settings_units(window):
    dialog = archive.PlcArchiveSettingsDialog(2.5, 0.2, window)
    assert dialog.event_window_seconds() == 2.5
    assert dialog.min_time_window.value() == 200
    dialog.min_time_window.setValue(400)
    assert dialog.min_time_window_seconds() == 0.4


@pytest.mark.parametrize(
    "shortcut, accepted", [("", False), ("D", False), ("Ctrl+A", True)]
)
def test_shortcut_validation(window, monkeypatch, shortcut, accepted):
    warnings = []
    monkeypatch.setattr(
        archive.QMessageBox, "warning", lambda *args: warnings.append(args)
    )
    dialog = ShortcutSettingsDialog("D", shortcut, window)
    dialog._validate_and_accept()
    assert bool(dialog.result()) == accepted
    assert bool(warnings) != accepted
