import sys
import time

from finance.app import sync_job

PY = [sys.executable, "-c"]


def _wait(timeout=10):
    t0 = time.time()
    while sync_job.status()["running"] and time.time() - t0 < timeout:
        time.sleep(0.05)
    return sync_job.status()


def test_runs_steps_and_reports_ok(tmp_path):
    steps = [("one", ["print('hello')"]), ("two", ["print('done')"])]
    assert sync_job.start(tmp_path, steps=steps, cli=PY)
    s = _wait()
    assert s["ok"] is True and s["error"] is None and s["log_tail"] == ["done"]


def test_one_run_at_a_time(tmp_path):
    assert sync_job.start(tmp_path, steps=[("slow", ["import time; time.sleep(1)"])], cli=PY)
    assert sync_job.start(tmp_path, steps=[("x", ["pass"])], cli=PY) is False
    assert _wait()["ok"] is True


def test_hung_step_is_killed_and_reported(tmp_path):
    assert sync_job.start(tmp_path, steps=[("sync", ["import time; time.sleep(30)"]), ("never", ["pass"])],
                          timeout_s=0.5, cli=PY)
    s = _wait()
    assert s["ok"] is False and "timed out" in s["error"] and s["running"] is False


def test_failing_step_stops_the_run(tmp_path):
    assert sync_job.start(tmp_path, steps=[("sync", ["raise SystemExit(3)"]), ("never", ["print('no')"])], cli=PY)
    s = _wait()
    assert s["ok"] is False and "exit 3" in s["error"]
