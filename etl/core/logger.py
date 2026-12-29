"""Log CLI per eksekusi. Setiap proses memiliki file sendiri agar rotasi tidak bertabrakan."""

import logging
import re
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4

from etl.core.config import ConfigError, log_config


@dataclass
class Execution:
    env: str
    day: object
    uid: str = field(default_factory=lambda: str(uuid4()))
    stage: str = "STARTUP"
    monitoring: int | None = None
    batch_id: object = None
    root: object = None
    batch: str = "-"
    retry: int = 0
    loaded: int = 0
    count: int | None = None
    difference: int | None = None
    recovered: bool = False
    event: str = ""
    secrets: tuple = field(default=(), repr=False)


_active = ContextVar("execution", default=None)


def current():
    return _active.get()


def update(**values):
    state = current()
    if state:
        for key, value in values.items():
            setattr(state, key, value)


def clean(message, state):
    text = str(message)
    for secret in state.secrets:
        text = text.replace(secret, "[disaring]")
    text = re.sub(r"(?i)\b(?:https?|postgres(?:ql)?|mysql)://\S+", "[URL disaring]", text)
    text = re.sub(r"(?i)\b[\w.-]*(?:password|passwd|token|secret|authorization|dsn)\s*[:=].*",
                  "[disaring]", text, flags=re.S)
    return text.replace("\r", " ").replace("\n", " ")


def now():
    return datetime.now().astimezone()


class Output(logging.Handler):
    def __init__(self, config, state):
        super().__init__()
        self.config = config
        self.state = state
        self.files = {}
        self.warned = False

    def warn(self):
        if not self.warned:
            self.warned = True
            print("WARNING Log permanen tidak dapat ditulis atau dirotasi.", file=sys.stderr)

    def rotate(self, kind, date):
        folder = self.config.directory / kind
        folder.mkdir(parents=True, exist_ok=True)
        pattern = re.compile(rf"{kind}_(\d{{8}})_[a-f0-9]{{32}}_(\d+)\.log")
        for path in folder.iterdir():
            match = pattern.fullmatch(path.name)
            if not match or path.is_symlink() or not path.is_file():
                continue
            try:
                old = datetime.strptime(match[1], "%Y%m%d").date()
            except ValueError:
                continue
            if (date - old).days > self.config.retention[kind]:
                try:
                    path.unlink()
                except OSError:
                    self.warn()
        prefix = f"{kind}_{date:%Y%m%d}_{self.state.uid.replace('-', '')}"
        index = self.files.get(kind, (None, 0))[1] + 1
        while True:
            path = folder / f"{prefix}_{index:03}.log"
            try:
                path.touch(exist_ok=False)
                self.files[kind] = date, index, path
                return path
            except FileExistsError:
                index += 1

    def emit(self, record):
        if record.levelno < logging.getLevelName(self.config.level) and not getattr(record, "summary", False):
            return
        state = self.state
        stamp = now()
        message = clean(record.getMessage(), state)
        record.msg, record.args = message, ()
        record.exc_info = record.exc_text = record.stack_info = None
        line = (f"{stamp.isoformat(timespec='milliseconds')} {record.levelname} "
                f"{state.env} trans_gadai execution_id={state.uid} as_of_date={state.day} "
                f"monitoring_id={state.monitoring or '-'} batch_id={state.batch_id or '-'} "
                f"batch={state.batch} retry={state.retry} stage={state.stage} | {message}")
        try:
            print(line, flush=True)
        except (OSError, UnicodeError):
            pass
        kinds = ["notification" if record.name.startswith("etl.notifications") else "pipeline"]
        if record.levelno >= logging.ERROR:
            kinds.append("error")
        data = (line + "\n").encode("utf-8")
        for kind in kinds:
            try:
                date, _, path = self.files.get(kind, (None, 0, None))
                if date != stamp.date() or path.stat().st_size + len(data) > self.config.max_bytes:
                    path = self.rotate(kind, stamp.date())
                with path.open("ab") as stream:
                    stream.write(data)
            except (OSError, ValueError):
                self.warn()


@contextmanager
def configure_logging(settings, day):
    """Batasi handler ke umur CLI dan kembalikan konfigurasi pemanggil setelahnya."""
    env = settings.get("APP_ENV") or "DEVELOPMENT"
    secrets = tuple(v for k, v in settings.items() if v and k in (
        "MYSQL_PASSWORD", "POSTGRES_PASSWORD", "TELEGRAM_BOT_TOKEN", "SMTP_PASSWORD"))
    state = Execution(env if re.fullmatch(r"[\w.-]{1,50}", env) else "UNKNOWN", day, secrets=secrets)
    token = _active.set(state)
    logger = logging.getLogger("etl")
    old = logger.level
    try:
        config = log_config(settings)
    except ConfigError as error:
        print(f"WARNING {error}. Menggunakan konfigurasi log bawaan.", file=sys.stderr)
        config = log_config({})
    output = Output(config, state)
    output.addFilter(lambda record: current() is state)
    logger.setLevel(min(logging.INFO, logging.getLevelName(config.level)))
    logger.addHandler(output)
    try:
        yield state
    finally:
        logger.removeHandler(output)
        logger.setLevel(old)
        output.close()
        _active.reset(token)
