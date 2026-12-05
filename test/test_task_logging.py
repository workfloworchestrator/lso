import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import requests
import responses

from lso.tasks import run_executable_proc_task, run_playbook_proc_task

JOB_ID = "6f1c7c4e-3f0d-4a51-9b7e-0c1d2e3f4a5b"
SENSITIVE_ARG = "sensitive-argument-value"
CALLBACK_URL = "http://localhost/api/processes/pid/callback/secret-callback-token"


def _run_executable(executable: Path, **_: Any) -> None:
    run_executable_proc_task(JOB_ID, str(executable), [SENSITIVE_ARG], CALLBACK_URL)


def _run_playbook(executable: Path, mocked_run: Callable) -> None:
    with patch("lso.tasks.run", new=mocked_run):
        run_playbook_proc_task(
            JOB_ID, str(executable), {}, "localhost", CALLBACK_URL, None, progress_is_incremental=True
        )


def _crash_playbook(executable: Path, **_: Any) -> None:
    def crash(**_: Any) -> None:
        msg = "runner crashed"
        raise RuntimeError(msg)

    responses.replace(responses.POST, CALLBACK_URL, body=requests.exceptions.ConnectionError("refused"))
    with patch("lso.tasks.run", new=crash), pytest.raises(RuntimeError):
        run_playbook_proc_task(
            JOB_ID, str(executable), {}, "localhost", CALLBACK_URL, None, progress_is_incremental=True
        )


@responses.activate
@pytest.mark.parametrize(
    "run_task",
    [
        pytest.param(_run_executable, id="executable"),
        pytest.param(_run_playbook, id="playbook"),
        pytest.param(_crash_playbook, id="playbook-failure-callback"),
    ],
)
def test_tasks_do_not_log_secrets(
    run_task: Callable[..., None],
    temp_executable: Path,
    mocked_ansible_runner_run: Callable,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neither executable arguments nor callback URLs reach the logs.

    Callers pass secrets as arguments, and the orchestrator's callback URLs carry the token that resumes the
    waiting workflow.
    """
    responses.post(CALLBACK_URL)
    with caplog.at_level(logging.DEBUG, logger="lso"):
        run_task(temp_executable, mocked_run=mocked_ansible_runner_run)

    assert JOB_ID in caplog.text
    assert SENSITIVE_ARG not in caplog.text
    assert "secret-callback-token" not in caplog.text
