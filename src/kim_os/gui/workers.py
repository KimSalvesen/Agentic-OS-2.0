"""Background invocation bridge: services run off the UI thread.

Every slow or side-effectful call (engine probing, understanding, owner
actions, snapshot polling) runs in the global thread pool; results and
errors come back as Qt signals delivered on the UI thread. The window never
blocks while Claude/Codex/Grok work.
"""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class JobSignals(QObject):
    done = Signal(object)
    error = Signal(str, str)      # human message, technical traceback
    progress = Signal(dict)       # runtime progress observer updates


class _Job(QRunnable):
    def __init__(
        self,
        fn: Callable[..., Any],
        signals: JobSignals,
        *,
        pass_progress: bool = False,
    ) -> None:
        super().__init__()
        self.fn = fn
        self.signals = signals
        self.pass_progress = pass_progress
        self.setAutoDelete(True)

    def run(self) -> None:  # executes in pool thread
        try:
            if self.pass_progress:
                result = self.fn(self._safe_progress)
            else:
                result = self.fn()
        except Exception as exc:
            self._safe_emit(self.signals.error, str(exc), traceback.format_exc())
        else:
            self._safe_emit(self.signals.done, result)

    def _safe_progress(self, update: dict) -> None:
        self._safe_emit(self.signals.progress, update)

    @staticmethod
    def _safe_emit(signal: Any, *args: Any) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:
            # The receiver (window) is already gone; nothing to report to.
            pass


class Invoker(QObject):
    """Owns job signal objects so they outlive the pool run."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self._live: set[JobSignals] = set()

    def run(
        self,
        fn: Callable[..., Any],
        *,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str, str], None] | None = None,
        on_progress: Callable[[dict], None] | None = None,
        pass_progress: bool = False,
    ) -> JobSignals:
        """Start fn in the pool. With pass_progress=True, fn receives one

        argument: a thread-safe callable that emits the progress signal."""

        signals = JobSignals(self)
        self._live.add(signals)

        def _cleanup(*_args: Any) -> None:
            self._live.discard(signals)
            signals.deleteLater()

        if on_done is not None:
            signals.done.connect(on_done)
        if on_error is not None:
            signals.error.connect(on_error)
        if on_progress is not None:
            signals.progress.connect(on_progress)
        signals.done.connect(_cleanup)
        signals.error.connect(_cleanup)
        self.pool.start(_Job(fn, signals, pass_progress=pass_progress))
        return signals
