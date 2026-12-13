import os
import sys
import threading
import time

import pytest

from dashboard import __main__ as entrypoint
from dashboard import launcher
from dashboard.launcher import backoff_delay, read_python_port, run_processes


def test_restarts_crashed_process(tmp_path):
    marker = tmp_path / "count"
    script = f"import pathlib; p = pathlib.Path('{marker}'); p.write_text(str(int(p.read_text() or 0) + 1) if p.exists() else '1')"
    stop = threading.Event()
    thread = threading.Thread(target=run_processes, args=({"once": [sys.executable, "-c", script]}, stop, 0.2), kwargs={"poll_seconds": 0.1})
    thread.start()
    time.sleep(1.5)
    stop.set()
    thread.join(5)
    assert int(marker.read_text()) >= 3


def test_stop_terminates_children():
    stop = threading.Event()
    thread = threading.Thread(target=run_processes, args=({"sleep": ["sleep", "60"]}, stop))
    thread.start()
    time.sleep(0.5)
    stop.set()
    thread.join(5)
    assert not thread.is_alive()


def test_stop_kills_child_ignoring_sigterm(tmp_path):
    pid_file = tmp_path / "pid"
    script = (
        "import os, pathlib, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"pathlib.Path('{pid_file}').write_text(str(os.getpid())); time.sleep(60)"
    )
    stop = threading.Event()
    thread = threading.Thread(target=run_processes, args=({"stubborn": [sys.executable, "-c", script]}, stop))
    thread.start()
    time.sleep(0.5)
    stop.set()
    thread.join(7)
    assert not thread.is_alive()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_backoff_doubles_up_to_cap():
    assert [backoff_delay(failures, 1.0) for failures in range(7)] == [1, 2, 4, 8, 16, 30, 30]


def _count_starts(tmp_path, name, seconds):
    marker = tmp_path / name
    script = f"import pathlib; p = pathlib.Path('{marker}'); p.write_text(p.read_text() + 'x' if p.exists() else 'x')"
    stop = threading.Event()
    thread = threading.Thread(target=run_processes, args=({name: [sys.executable, "-c", script]}, stop, 0.1), kwargs={"poll_seconds": 0.1})
    thread.start()
    time.sleep(seconds)
    stop.set()
    thread.join(5)
    return len(marker.read_text())


def test_crash_loop_backs_off(tmp_path):
    assert 3 <= _count_starts(tmp_path, "backoff", 2.0) <= 5


def test_backoff_resets_after_stable_run(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "STABLE_AFTER_SECONDS", 0)
    assert _count_starts(tmp_path, "reset", 2.0) >= 7


def test_read_python_port_from_config_text():
    assert read_python_port("python_port: 8123\nplugins: [server]\n") == 8123
    assert read_python_port("python_port: 8123  # why\n") == 8123
    assert read_python_port("plugins: [server]\n") == 8001
    assert read_python_port("nested:\n  python_port: 9\n") == 8001
    assert read_python_port('python_port: "8123"\n') == 8123
    assert read_python_port("python_port: '8123'\n") == 8123
    with pytest.raises(ValueError, match="'eighty' is not a port number"):
        read_python_port("python_port: eighty\n")


def test_launch_with_unparseable_port_exits_with_clear_error(tmp_path, monkeypatch, capsys):
    config = tmp_path / "dashboard.yaml"
    config.write_text("python_port: eighty\n")
    monkeypatch.setattr("sys.argv", ["dashboard", "launch", "--config", str(config)])
    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main()
    assert exit_info.value.code == 1
    assert "python_port 'eighty' is not a port number" in capsys.readouterr().err

