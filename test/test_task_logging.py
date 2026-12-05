import logging
import traceback
from collections.abc import Callable
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import requests
import responses

from lso.tasks import run_executable_proc_task, run_playbook_proc_task

JOB_ID = "6f1c7c4e-3f0d-4a51-9b7e-0c1d2e3f4a5b"
SENSITIVE_ARG = "sensitive-argument-value"
CALLBACK_TOKEN = "secret-callback-token"  # noqa: S105
CALLBACK_URL = f"http://localhost/api/processes/pid/callback/{CALLBACK_TOKEN}"
#: What `requests` raises for a refused connection: its message quotes the URL.
REFUSED = requests.exceptions.ConnectionError(f"Max retries exceeded with url: {CALLBACK_URL}")


class _FinishedRunner:
    status = "successful"
    rc = 0
    stdout = StringIO("ok")


def _finish_run(**kwargs: Any) -> None:
    kwargs["finished_callback"](_FinishedRunner())


def _crash_run(**_: Any) -> None:
    msg = "runner crashed"
    raise RuntimeError(msg)


def _run_executable(executable: Path) -> None:
    run_executable_proc_task(JOB_ID, str(executable), [SENSITIVE_ARG], CALLBACK_URL)


def _run_playbook_with(fake_run: Callable[..., None]) -> Callable[[Path], None]:
    def run_task(executable: Path) -> None:
        with patch("lso.tasks.run", new=fake_run):
            run_playbook_proc_task(
                JOB_ID, str(executable), {}, "localhost", CALLBACK_URL, None, progress_is_incremental=True
            )

    return run_task


@responses.activate
@pytest.mark.parametrize(
    ("run_task", "callback_response"),
    [
        pytest.param(_run_executable, {"status": 200}, id="executable"),
        pytest.param(_run_executable, {"status": 500}, id="executable-callback-rejected"),
        pytest.param(_run_executable, {"body": REFUSED}, id="executable-callback-refused"),
        pytest.param(_run_playbook_with(_finish_run), {"status": 200}, id="playbook"),
        pytest.param(_run_playbook_with(_finish_run), {"status": 500}, id="playbook-callback-rejected"),
        pytest.param(_run_playbook_with(_finish_run), {"body": REFUSED}, id="playbook-callback-refused"),
        pytest.param(_run_playbook_with(_crash_run), {"body": REFUSED}, id="playbook-failure-callback-refused"),
    ],
)
def test_tasks_do_not_log_secrets(
    run_task: Callable[[Path], None],
    callback_response: dict[str, Any],
    temp_executable: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neither executable arguments nor callback URLs reach the logs, not even when delivering a callback fails.

    Callers pass secrets as arguments, and the orchestrator's callback URLs carry the token that resumes the
    waiting workflow. An exception escaping a task is logged by whatever runs it, a thread pool or a Celery
    worker, so its whole traceback counts as logged too.
    """
    responses.post(CALLBACK_URL, **callback_response)
    with caplog.at_level(logging.DEBUG, logger="lso"):
        try:
            run_task(temp_executable)
        except Exception as e:  # noqa: BLE001
            escaped = "".join(traceback.format_exception(e))
        else:
            escaped = ""

    logged = caplog.text + escaped
    assert JOB_ID in caplog.text
    assert SENSITIVE_ARG not in logged
    assert CALLBACK_TOKEN not in logged
