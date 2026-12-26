import threading

import pytest

from src.infra.background import Background


def test_work_runs_in_order_and_a_failure_stops_none_of_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    background, done = Background("test"), list[int]()

    def fail() -> None:
        raise RuntimeError("no")

    background.add(lambda: done.append(1))
    background.add(fail)
    background.add(lambda: done.append(2))
    background.flush()

    assert done == [1, 2]
    assert "background test failed" in caplog.text


def test_work_past_the_cap_is_dropped_until_there_is_room() -> None:
    background, done = Background("test", most_waiting=1), list[int]()
    release = threading.Event()

    def wait() -> None:
        _ = release.wait(5)

    background.add(wait)
    background.add(lambda: done.append(1))
    release.set()
    background.flush()
    background.add(lambda: done.append(2))
    background.flush()

    assert done == [2]
