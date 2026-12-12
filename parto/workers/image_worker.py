# parto/workers/image_worker.py
"""
Parto v0.3.1 - Multithreaded Image Task Worker
Keeps GUI responsive by running compute-intensive operations off the main thread.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Callable, Any, Optional, Set
from PySide6.QtCore import QThread, Signal, QObject, Slot


class ImageWorkerThread(QThread):
    """
    Dedicated background thread for compute-heavy image transformations,
    filters, large resizes, or export encoding.

    Uses `result_ready` instead of shadowing Qt's native `QThread.finished`
    lifecycle signal so thread cleanup always runs after OS thread exit.
    """
    result_ready = Signal(object)  # Emits result on completion
    error = Signal(str)            # Emits error message if failed
    progress = Signal(int)         # Emits percentage progress if applicable

    def __init__(
        self,
        task_fn: Callable[..., Any],
        *args: Any,
        parent: Optional[QObject] = None,
        **kwargs: Any,
    ):
        super().__init__(parent)
        self.task_fn = task_fn
        self.args = args
        self.kwargs = kwargs

    def run(self) -> None:
        try:
            result = self.task_fn(*self.args, **self.kwargs)
            if not self.isInterruptionRequested():
                self.result_ready.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class AsyncOperationRunner(QObject):
    """
    Manages starting background workers and wiring completion/error handlers
    without shadowing Qt thread-exit lifecycle or blocking the UI thread.
    """

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._current_worker: Optional[ImageWorkerThread] = None
        self._active_workers: Set[ImageWorkerThread] = set()

    def is_running(self) -> bool:
        return any(w.isRunning() for w in list(self._active_workers))

    def run_task(
        self,
        task_fn: Callable[..., Any],
        *args: Any,
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        **kwargs: Any,
    ) -> ImageWorkerThread:
        """Start task on a background worker thread."""
        worker = ImageWorkerThread(task_fn, *args, parent=self, **kwargs)
        self._current_worker = worker
        self._active_workers.add(worker)

        if on_success:
            worker.result_ready.connect(on_success)
        if on_error:
            worker.error.connect(on_error)

        worker.finished.connect(self._on_worker_finished)
        worker.start()
        return worker

    @Slot()
    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, ImageWorkerThread):
            worker.wait(50)
            self._active_workers.discard(worker)
            if self._current_worker is worker:
                self._current_worker = None
            worker.deleteLater()

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Request interruption and wait cleanly for active worker threads."""
        for worker in list(self._active_workers):
            worker.requestInterruption()
            if worker.isRunning():
                worker.quit()
            worker.wait(timeout_ms)
            self._active_workers.discard(worker)
            if self._current_worker is worker:
                self._current_worker = None
            worker.deleteLater()
        self._current_worker = None
