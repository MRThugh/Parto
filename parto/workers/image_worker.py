# parto/workers/image_worker.py
"""
Parto v0.3.1 - Multithreaded Image Task Worker
Keeps GUI responsive by running compute-intensive operations off the main thread.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import threading
from typing import Callable, Any, Dict, Optional, Set
from PySide6.QtCore import QThread, Signal, QObject, QTimer, Slot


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
            if not self.isInterruptionRequested():
                self.error.emit(str(e))


class AsyncOperationRunner(QObject):
    """
    Manages starting background workers and wiring completion/error handlers
    without shadowing Qt thread-exit lifecycle or blocking the UI thread.
    Supports optional task_key deduplication and QTimer timeout cancellation.
    """

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._current_worker: Optional[ImageWorkerThread] = None
        self._active_workers: Set[ImageWorkerThread] = set()
        self._keyed_workers: Dict[str, ImageWorkerThread] = {}
        self._worker_keys: Dict[ImageWorkerThread, str] = {}
        self._worker_timers: Dict[ImageWorkerThread, QTimer] = {}
        self._worker_cancel_events: Dict[ImageWorkerThread, threading.Event] = {}

    def is_running(self) -> bool:
        return any(w.isRunning() for w in list(self._active_workers))

    def is_task_running(self, task_key: str) -> bool:
        w = self._keyed_workers.get(task_key)
        return w is not None and w.isRunning()

    def run_task(
        self,
        task_fn: Callable[..., Any],
        *args: Any,
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        **kwargs: Any,
    ) -> ImageWorkerThread:
        """Start task on a background worker thread."""
        worker = self._start_worker(
            task_fn,
            *args,
            on_success=on_success,
            on_error=on_error,
            **kwargs,
        )
        assert worker is not None
        return worker

    def run_guarded_task(
        self,
        task_fn: Callable[..., Any],
        *args: Any,
        task_key: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        on_timeout: Optional[Callable[[], None]] = None,
        **kwargs: Any,
    ) -> Optional[ImageWorkerThread]:
        """Start a task guarded against duplicate task_key execution and runaway timeouts."""
        if task_key and self.is_task_running(task_key):
            return None
        return self._start_worker(
            task_fn,
            *args,
            task_key=task_key,
            timeout_ms=timeout_ms,
            cancel_event=cancel_event,
            on_success=on_success,
            on_error=on_error,
            on_timeout=on_timeout,
            **kwargs,
        )

    def _start_worker(
        self,
        task_fn: Callable[..., Any],
        *args: Any,
        task_key: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        on_timeout: Optional[Callable[[], None]] = None,
        **kwargs: Any,
    ) -> Optional[ImageWorkerThread]:
        worker = ImageWorkerThread(task_fn, *args, parent=self, **kwargs)
        self._current_worker = worker
        self._active_workers.add(worker)
        if task_key:
            self._keyed_workers[task_key] = worker
            self._worker_keys[worker] = task_key
        if cancel_event is not None:
            self._worker_cancel_events[worker] = cancel_event

        if on_success:
            worker.result_ready.connect(on_success)
        if on_error:
            worker.error.connect(on_error)

        if timeout_ms is not None and timeout_ms > 0:
            timer = QTimer(self)
            timer.setSingleShot(True)

            def _handle_timeout(w: ImageWorkerThread = worker) -> None:
                ev = self._worker_cancel_events.get(w)
                if ev is not None:
                    ev.set()
                w.requestInterruption()
                if on_timeout is not None:
                    on_timeout()
                elif on_error is not None:
                    on_error("Background operation timed out.")

            timer.timeout.connect(_handle_timeout)
            self._worker_timers[worker] = timer
            timer.start(int(timeout_ms))

        worker.finished.connect(self._on_worker_finished)
        worker.start()
        return worker

    def _cleanup_worker(self, worker: ImageWorkerThread) -> None:
        timer = self._worker_timers.pop(worker, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        self._worker_cancel_events.pop(worker, None)
        key = self._worker_keys.pop(worker, None)
        if key and self._keyed_workers.get(key) is worker:
            self._keyed_workers.pop(key, None)
        self._active_workers.discard(worker)
        if self._current_worker is worker:
            self._current_worker = None
        worker.deleteLater()

    @Slot()
    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, ImageWorkerThread):
            worker.wait(50)
            self._cleanup_worker(worker)

    def cancel_all(self) -> None:
        """Signal all running tasks to cancel without blocking the event loop."""
        for worker in list(self._active_workers):
            ev = self._worker_cancel_events.get(worker)
            if ev is not None:
                ev.set()
            worker.requestInterruption()

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Request interruption and wait cleanly for active worker threads."""
        for worker in list(self._active_workers):
            ev = self._worker_cancel_events.get(worker)
            if ev is not None:
                ev.set()
            worker.requestInterruption()
            if worker.isRunning():
                worker.quit()
            worker.wait(timeout_ms)
            self._cleanup_worker(worker)
        self._current_worker = None

