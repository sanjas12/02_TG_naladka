import importlib
import sys
from unittest.mock import Mock

import pytest


@pytest.fixture
def entry(monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    return importlib.import_module("main")


@pytest.mark.parametrize("code", [0, 1])
def test_startup_returns_event_loop_status(entry, monkeypatch, code):
    application = Mock()
    application.return_value.exec_.return_value = code
    window = Mock()
    monkeypatch.setattr(entry, "QApplication", application)
    monkeypatch.setattr(entry, "QIcon", Mock())
    monkeypatch.setattr(entry, "MainWindowUI", window)
    logic = Mock()
    monkeypatch.setattr(entry, "MainLogic", logic)
    monkeypatch.setattr(entry.cfg, "load_runtime_settings", Mock())
    monkeypatch.setattr(entry.logging, "basicConfig", Mock())
    monkeypatch.setattr(entry, "ctypes", Mock())
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == code
    window.return_value.show.assert_called_once()
    logic.assert_called_once_with(window.return_value)


def test_crash_log_records_exception(entry, tmp_path, monkeypatch):
    monkeypatch.setattr(entry.cfg, "LOG_FILE", tmp_path / "app.log")
    app = Mock()
    app.instance.return_value = None
    monkeypatch.setattr(entry, "QApplication", app)
    with pytest.raises(SystemExit) as exc:
        entry.excepthook(ValueError, ValueError("bad data"), None)
    assert exc.value.code == 1
    assert "ValueError: bad data" in (tmp_path / "crash.log").read_text("utf-8")
