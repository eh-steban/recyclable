"""Work a caller does not wait for, done in order on one thread."""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger(__name__)


class Background:
    """Kept in memory only, so a crash loses what is waiting; a normal exit
    finishes it. Work past `most_waiting` is dropped, so a slow database
    cannot fill the memory."""

    def __init__(self, name: str, most_waiting: int = 1000) -> None:
        self._name: str = name
        self._thread: ThreadPoolExecutor = ThreadPoolExecutor(1, name)
        self._room: threading.Semaphore = threading.Semaphore(most_waiting)

    def add(self, work: Callable[[], None]) -> None:
        if not self._room.acquire(blocking=False):
            logger.warning("background %s: full, work dropped", self._name)
            return
        self._thread.submit(work).add_done_callback(self._done)

    def flush(self) -> None:
        """Wait for what was added before."""
        self._thread.submit(lambda: None).result()

    def _done(self, work: Future[None]) -> None:
        self._room.release()
        if work.exception() is not None:
            logger.error(
                "background %s failed", self._name, exc_info=work.exception()
            )
