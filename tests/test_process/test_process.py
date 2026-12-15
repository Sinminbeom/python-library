import multiprocessing
import time
from multiprocessing.queues import Queue
from queue import Empty

import pytest

from python_library.process.process import abProcess, abProcessing


class SleepingProcessing(abProcessing):
    def action(self) -> None:
        time.sleep(0.01)


def test_stop_before_start_is_preserved():
    process = SleepingProcessing()
    process.stop()
    process.start()
    process.join(timeout=5)

    assert process.exitcode == 0


class NameProbe(abProcess):
    def __init__(self, reply: Queue | None = None) -> None:
        super().__init__()
        self._reply = reply

    def action(self) -> None:
        assert self._reply is not None
        self._reply.put(NameProbe().name)


# README "이름 자동 생성"에 적은 한계(자식에서 만든 이름은 부모 쪽과 겹칠 수 있음)를 고정한다.
# 이 테스트가 깨지면 README의 해당 설명도 함께 고친다.
def test_auto_name_counter_restarts_in_forkserver_child(forkserver: None):
    reply = multiprocessing.Queue()
    probe = NameProbe(reply)
    probe.start()
    try:
        child_name = reply.get(timeout=10)
        probe.join(timeout=5)
    except Empty:
        probe.join(timeout=5)
        pytest.fail(f"child sent no name (exitcode={probe.exitcode})")
    finally:
        if probe.is_alive():
            probe.terminate()
            probe.join()
        reply.close()
        reply.join_thread()

    assert probe.exitcode == 0
    assert child_name == "NameProbe1"
