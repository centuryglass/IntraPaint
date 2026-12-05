"""Runs the work Qt has queued without running the event loop, so tests can finish deferred work deterministically.

A settle round delivers posted events, then fires pending single-shot timers as if their intervals had passed. Static
`QTimer.singleShot(0, ...)` calls arrive as posted events, so a round delivers them too. Timers are found through their
Python wrappers, which covers the timers IntraPaint starts but not Qt's internal ones.
"""
import gc
from collections import Counter
from typing import Optional

from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, QObject, QTimer

from intrapaint.hotkey_filter import HotkeyFilter

# Rounds `settle` runs before it gives up on the queued work ever finishing.
MAX_SETTLE_ROUNDS = 50


def owner_chain(obj: QObject) -> str:
    """Names an object and its parents, for failure messages."""
    names = []
    current: Optional[QObject] = obj
    while current is not None:
        names.append(type(current).__name__)
        current = current.parent()
    return ' < '.join(names)


def app_timers_and_animations() -> tuple[list[QTimer], list[QAbstractAnimation]]:
    """Returns every Python-wrapped timer that is active, and every animation that is running.

    `gc.get_objects` only finds objects the running test created, since the cycle check freezes older ones
    (`qt_cycles.start_test`). Objects that outlive every test are added from their owners, so each test sees them.
    """
    timers: list[QTimer] = []
    animations: list[QAbstractAnimation] = []
    long_lived: list[QObject] = HotkeyFilter().findChildren(QObject)
    found: dict[int, object] = {id(obj): obj for obj in gc.get_objects()}
    found.update({id(obj): obj for obj in long_lived})
    for obj in found.values():
        try:
            if isinstance(obj, QTimer) and obj.isActive():
                timers.append(obj)
            elif isinstance(obj, QAbstractAnimation) and obj.state() == QAbstractAnimation.State.Running:
                animations.append(obj)
        except RuntimeError:  # The wrapped C++ object is already deleted.
            continue
    return timers, animations


def fire_pending_single_shot_timers(max_interval: Optional[int] = None) -> list[str]:
    """Fires pending single-shot timers now, as if their intervals had passed, and names the timers fired.

    With `max_interval`, only timers whose interval in milliseconds is at most that value fire.
    """
    timers = [timer for timer in app_timers_and_animations()[0]
              if timer.isSingleShot() and (max_interval is None or timer.interval() <= max_interval)]
    for timer in timers:
        timer.stop()
        timer.timeout.emit()
    return [owner_chain(timer) for timer in timers]


class _EventCounter(QObject):
    """Counts the events the application delivers, by event type and receiver class."""

    def __init__(self) -> None:
        super().__init__()
        self.counts: Counter[tuple[str, str]] = Counter()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # pylint: disable=invalid-name
        """Counts every event, without filtering it."""
        self.counts[(event.type().name, type(watched).__name__)] += 1
        return False


def settle_round(max_interval: Optional[int] = None) -> tuple[Counter[tuple[str, str]], list[str]]:
    """Delivers posted events, then fires pending single-shot timers, returning the events delivered and the timers
    fired. `max_interval` limits which timers fire, as in `fire_pending_single_shot_timers`."""
    app = QCoreApplication.instance()
    assert app is not None
    counter = _EventCounter()
    app.installEventFilter(counter)
    try:
        QCoreApplication.sendPostedEvents()
        fired = fire_pending_single_shot_timers(max_interval)
    finally:
        app.removeEventFilter(counter)
    return counter.counts, fired


def settle(max_rounds: int = MAX_SETTLE_ROUNDS) -> None:
    """Runs settle rounds that fire only zero-interval timers, until a round delivers no event and fires no timer.

    Timers with a real interval keep waiting, so work scheduled for later, such as an autosave, doesn't run early.
    Raises AssertionError naming the last round's events and timers if work is still queued after `max_rounds`.
    """
    events: Counter[tuple[str, str]] = Counter()
    fired: list[str] = []
    for _ in range(max_rounds):
        events, fired = settle_round(max_interval=0)
        if not events and not fired:
            return
    raise AssertionError(f'Queued work kept arriving after {max_rounds} settle rounds. Last round delivered '
                         f'{dict(events)} and fired {fired}')
