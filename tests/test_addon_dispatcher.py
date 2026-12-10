from __future__ import annotations

import queue
import threading
import types
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_addon_session_commands import load_server


def make_dispatcher(monkeypatch, *, events=True):
    server = load_server(monkeypatch)
    owner = threading.get_ident()
    core = server.QtCore
    monkeypatch.setattr(core.QObject, "thread", lambda self: owner, raising=False)
    monkeypatch.setattr(core.QObject, "event", lambda self, event: False, raising=False)
    core.QThread = types.SimpleNamespace(currentThread=threading.get_ident)
    posted = queue.Queue()
    timers = []

    class Timer:
        def __init__(self, parent):
            self.active = False
            self.timeout = types.SimpleNamespace(connect=self.connect)
            timers.append(self)

        def connect(self, callback):
            self.callback = callback

        def setInterval(self, interval):
            self.interval = interval

        def start(self):
            self.active = True

        def stop(self):
            self.active = False

    core.QTimer = Timer
    if events:

        class Event:
            Type = int
            registerEventType = staticmethod(lambda: 1001)

            def __init__(self, kind):
                self.kind = kind

            def type(self):
                return self.kind

        def remove_posted(receiver, kind):
            while not posted.empty():
                target, event = posted.get_nowait()
                assert target is receiver and event.type() == kind

        core.QEvent = Event
        core.QCoreApplication = types.SimpleNamespace(
            postEvent=lambda receiver, event: posted.put((receiver, event)),
            removePostedEvents=remove_posted,
        )
    dispatcher = server._Dispatcher()
    dispatcher.start()
    return dispatcher, posted, timers


def deliver(posted):
    receiver, event = posted.get(timeout=5)
    assert receiver.event(event)


def test_event_wakes_main_thread_without_timer(monkeypatch):
    dispatcher, posted, timers = make_dispatcher(monkeypatch)
    owner = threading.get_ident()
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(dispatcher.call, lambda: {"thread": threading.get_ident()}, 5)
        deliver(posted)
        assert result.result(timeout=5) == {"thread": owner}
    assert timers == []
    assert dispatcher.call(lambda: {"direct": True}) == {"direct": True}
    assert posted.empty()
    assert not dispatcher.event(types.SimpleNamespace(type=lambda: 42))
    dispatcher.stop()


def test_concurrent_requests_and_enqueue_during_drain(monkeypatch):
    dispatcher, posted, timers = make_dispatcher(monkeypatch)
    executed = []

    def callback(index):
        executed.append(index)
        return {"index": index}

    with ThreadPoolExecutor(16) as pool:
        # Repeated waves exercise enqueue after the previous drain observed an empty queue.
        for wave in range(4):
            futures = [
                pool.submit(dispatcher.call, lambda i=i: callback(i), 5)
                for i in range(wave * 16, (wave + 1) * 16)
            ]
            for _ in futures:
                deliver(posted)
            assert [future.result(timeout=5)["index"] for future in futures] == list(
                range(wave * 16, (wave + 1) * 16)
            )

        nested = []

        def enqueue_during_callback():
            nested.append(pool.submit(dispatcher.call, lambda: callback(64), 5))
            # Wait for the worker's post while _drain is still executing this callback.
            posted.get(timeout=5)
            return {"outer": True}

        outer = pool.submit(dispatcher.call, enqueue_during_callback, 5)
        deliver(posted)
        assert outer.result(timeout=5) == {"outer": True}
        assert nested[0].result(timeout=5) == {"index": 64}
    assert sorted(executed) == list(range(65))
    assert dispatcher._tasks.empty()
    assert timers == []
    dispatcher.stop()


def test_stop_racing_enqueues_completes_waiters_and_cleans_events(monkeypatch):
    dispatcher, posted, _ = make_dispatcher(monkeypatch)
    executed = []
    with ThreadPoolExecutor(16) as pool:
        futures = [
            pool.submit(dispatcher.call, lambda: executed.append(True), 5) for _ in range(64)
        ]
        stale_receiver, stale_event = posted.get(timeout=5)
        dispatcher.stop()
        for future in futures:
            assert "dispatcher stopped" in future.result(timeout=5)["error"]
    assert stale_receiver.event(stale_event)
    assert not executed
    assert posted.empty()
    assert dispatcher._tasks.empty()
    dispatcher.stop()
    dispatcher.start()
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(dispatcher.call, lambda: {"restarted": True}, 5)
        deliver(posted)
        assert result.result(timeout=5) == {"restarted": True}
    dispatcher.stop()


def test_minimal_qt_falls_back_to_timer(monkeypatch):
    dispatcher, _, timers = make_dispatcher(monkeypatch, events=False)
    timer = timers[0]
    assert timer.interval == 40
    assert timer.active
    enqueued = threading.Event()
    original_put = dispatcher._tasks.put

    def put(task):
        original_put(task)
        enqueued.set()

    monkeypatch.setattr(dispatcher._tasks, "put", put)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(dispatcher.call, lambda: {"fallback": True}, 5)
        assert enqueued.wait(5)
        timer.callback()
        assert result.result(timeout=5) == {"fallback": True}
    dispatcher.stop()
    assert not timer.active


def test_expired_event_request_never_executes(monkeypatch):
    dispatcher, posted, _ = make_dispatcher(monkeypatch)
    executed = []
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(dispatcher.call, lambda: executed.append(True), 0)
        with pytest.raises(TimeoutError):
            result.result(timeout=5)
    deliver(posted)
    assert executed == []
    assert dispatcher._tasks.empty()
    dispatcher.stop()
