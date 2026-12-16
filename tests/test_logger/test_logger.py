import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from python_library.logger.app_logger import AppLogger

CONF_DIR = Path(__file__).parent
LOGGER_NAME = "python-library"


@pytest.fixture(autouse=True)
def log_dir(tmp_path, monkeypatch) -> Path:
    # conf의 파일 핸들러가 ./logs 상대 경로에 쓰므로 tmp_path를 작업 폴더로 둔다
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs").mkdir()
    return tmp_path / "logs"


@pytest.fixture
def configure(monkeypatch) -> Iterator[Callable[[str], AppLogger]]:
    # set_config로 바뀐 클래스 속성을 되돌리고 테스트 뒤 싱글턴을 비워, 이후 instance() 호출이 테스트 conf로 만든 인스턴스를 받지 않게 한다
    monkeypatch.setattr(AppLogger, "CONFIG_PATH", AppLogger.CONFIG_PATH)
    monkeypatch.setattr(AppLogger, "NAME", AppLogger.NAME)
    # fileConfig가 바꾼 로거의 level·propagate·disabled를 되돌리고 conf가 붙인 핸들러를 뗀다.
    # fileConfig가 떼거나 닫은 기존 핸들러는 되살리지 않는다
    root = logging.getLogger()
    target = logging.getLogger(LOGGER_NAME)
    states = {
        lg: (lg.level, lg.propagate, lg.disabled)
        for lg in [root, *logging.Logger.manager.loggerDict.values()]
        if isinstance(lg, logging.Logger)
    }
    installed: list[tuple[logging.Logger, logging.Handler]] = []

    def _configure(conf_name: str) -> AppLogger:
        AppLogger.reset()
        AppLogger.set_config(str(CONF_DIR / conf_name), LOGGER_NAME)
        before = {(lg, h) for lg in (root, target) for h in lg.handlers}
        try:
            return AppLogger.instance()
        finally:
            # fileConfig가 중간에 실패해도 그때까지 붙인 핸들러를 teardown에서 떼도록 기록한다
            installed.extend(
                (lg, h)
                for lg in (root, target)
                for h in lg.handlers
                if (lg, h) not in before
            )

    yield _configure

    try:
        for lg, handler in installed:
            lg.removeHandler(handler)
            handler.close()
        for lg, (level, propagate, disabled) in states.items():
            lg.setLevel(level)
            lg.propagate = propagate
            lg.disabled = disabled
    finally:
        AppLogger.reset()


def test_logger(configure, log_dir):
    logger = configure("logging.conf")

    logger.info("test")
    logger.info("테스트")

    log = (log_dir / "python-library.log").read_text(encoding="utf-8")
    assert "INFO - " in log
    assert "테스트" in log


def test_json_formatter_via_conf(configure, capsys):
    logger = configure("logging_json.conf")

    logger.info("conf 기반 JSON 포맷 테스트")

    captured = capsys.readouterr()
    record = json.loads(captured.out.strip())

    assert record["level"] == "INFO"
    assert record["logger"] == LOGGER_NAME
    assert record["message"] == "conf 기반 JSON 포맷 테스트"
    assert "timestamp" in record
    assert "thread_id" in record


def test_rich_logger(configure, log_dir):
    logger = configure("logging_rich.conf")

    logger.info("info test")
    logger.error("[bold red]리치 마크업 에러 메시지[/bold red]")

    log = (log_dir / "python-library.log").read_text(encoding="utf-8")
    assert "리치 마크업 에러 메시지" in log
