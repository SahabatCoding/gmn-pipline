from collections import Counter
from datetime import datetime

import subprocess

import pytest

from tests.support.database import isolated as isolated
from tests.support.database import outstanding_pg as outstanding_pg
from tests.support.staging import db as db


def pytest_addoption(parser):
    parser.addoption("--send-test-telegram", action="store_true",
                     help="Kirim satu pesan [TES] hanya dari tests/e2e/live_telegram.py.")


@pytest.fixture
def settings():
    return {
        f"{prefix}_{field}": value
        for prefix, port in (("MYSQL", "3306"), ("POSTGRES", "5432"))
        for field, value in {
            "HOST": "localhost",
            "PORT": port,
            "DATABASE": prefix.lower(),
            "USER": "test",
            "PASSWORD": "fake-secret",
        }.items()
    }


@pytest.fixture(autouse=True)
def isolate_notifications(monkeypatch, tmp_path):
    """Tes tidak memakai kanal PIC atau log milik operator."""
    monkeypatch.setenv("NOTIFICATION_ENABLED", "false")
    monkeypatch.setenv("LOG_DIRECTORY", str(tmp_path / "logs"))
    monkeypatch.setattr("etl.notifications.queue.DIRECTORY", tmp_path / "queue")


_EXTRACT_NOTES = pytest.StashKey[dict[str, list[str]]]()


@pytest.fixture
def extract_record(request):
    """Pertahankan bukti sebelum dan sesudah teardown untuk laporan sesi."""
    notes = request.config.stash.setdefault(_EXTRACT_NOTES, {})
    return notes.setdefault(request.node.nodeid, []).append


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """Simpan satu hasil per kasus, termasuk kegagalan setup atau teardown."""
    if config.option.collectonly:
        return
    results = {}
    extract_notes = config.stash.get(_EXTRACT_NOTES, {})
    for status in ("passed", "skipped", "xfailed", "xpassed", "failed", "error"):
        for report in terminalreporter.stats.get(status, ()):
            results[report.nodeid] = status
    if not results:
        return
    directory = config.rootpath / "report"
    directory.mkdir(exist_ok=True)
    path = directory / f"{datetime.now():%Y%m%d_%H%M%S_%f}_pytest.md"
    totals = Counter(results.values())
    lines = [
        "# Hasil pytest GMN", "",
        f"Kode keluar {int(exitstatus)} · {len(results)} kasus · "
        + " · ".join(f"{count} {status}" for status, count in totals.items()),
        "", "| Kasus | Hasil |", "|---|---|",
    ]
    for node, status in sorted(results.items()):
        label = node.replace("|", "&#124;")
        lines.append(f"| `{label}` | {status} |")
    if any("test_OPF_" in node or "test_OPA_" in node for node in results):
        args = subprocess.list2cmdline(config.invocation_params.args)
        lines.extend(["", "## Sesi tahap 15", "", f"Perintah `python -m pytest {args}`", "",
                      " / ".join(f"{status} {totals[status]}" for status in
                                 ("passed", "failed", "error", "skipped")), "",
                      "Durasi transfer dan finalisasi tidak mencakup setup dan cleanup fixture."])
    for node, notes in sorted(extract_notes.items()):
        lines.extend(["", f"## {node}", ""])
        lines.extend(f"- {note}" for note in notes)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    terminalreporter.write_line(f"Laporan pytest: {path}")
