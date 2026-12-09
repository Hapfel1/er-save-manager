"""Tk finalizers run on the main thread only."""

import threading

from er_save_manager.ui.utils import _main_thread_finalizer


def test_finalizer_deferred_off_main_thread():
    calls = []

    class Obj:
        pass

    finalize = _main_thread_finalizer(lambda obj: calls.append(obj))
    worker_obj, main_obj = Obj(), Obj()
    worker = threading.Thread(target=finalize, args=(worker_obj,))
    worker.start()
    worker.join(5)
    assert not worker.is_alive()
    assert calls == []
    finalize(main_obj)
    assert calls == [worker_obj, main_obj]
