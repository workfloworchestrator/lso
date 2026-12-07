# Copyright 2024 GÉANT Vereniging.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
import json
from collections.abc import Callable
from pathlib import Path

import pytest
import responses
from starlette import status

from lso.playbook import run_playbook
from lso.tasks import run_playbook_proc_task

TEST_CALLBACK_URL = "http://localhost/callback"
TEST_PROGRESS_URL = "http://localhost/progress"


@responses.activate
def test_playbook_execution() -> None:
    callback = responses.post(TEST_CALLBACK_URL)
    run_playbook(
        playbook_path=Path(__file__).parent / "test-playbook.yaml",
        extra_vars={},
        inventory="127.0.0.1",
        callback=TEST_CALLBACK_URL,
        progress=TEST_PROGRESS_URL,
        progress_is_incremental=True,
    )

    responses.assert_call_count(TEST_CALLBACK_URL, 1)
    assert callback.status == status.HTTP_200_OK


PLAYBOOK_ON_ALL_HOSTS = """\
- hosts: all
  connection: local
  gather_facts: false
  tasks:
    - ansible.builtin.debug:
        msg: "ran against {{ inventory_hostname }}"
"""


def _inventory_data_file(tmp_path: Path) -> Path:
    path = tmp_path / "inventory.ini"
    path.write_text("host-read-from-file\n")
    return path


def _inventory_script(tmp_path: Path) -> Path:
    path = tmp_path / "inventory.sh"
    marker = tmp_path / "script-was-executed"
    path.write_text(f'#!/bin/sh\ntouch {marker}\necho \'{{"all": {{"hosts": ["host-read-from-file"]}}}}\'\n')
    path.chmod(0o755)
    return path


def _inventory_directory(tmp_path: Path) -> Path:
    path = tmp_path / "inventory.d"
    path.mkdir()
    _inventory_data_file(path)
    return path


@responses.activate
@pytest.mark.parametrize(
    "make_inventory_source",
    [
        pytest.param(_inventory_data_file, id="data-file"),
        pytest.param(_inventory_script, id="executable-file"),
        pytest.param(_inventory_directory, id="directory"),
    ],
)
def test_string_inventory_is_never_read_as_a_path(
    tmp_path: Path, make_inventory_source: Callable[[Path], Path]
) -> None:
    """A string inventory naming an existing path is a hostname, never an inventory source to load or run.

    Handed a string, `ansible-runner` passes it to Ansible as an inventory source whenever a file of that name
    exists. Ansible then reads that file, or runs it as an inventory script when it is executable, so a caller
    could make the server load or execute any file on the host. The run must target the string as one host.
    """
    source = make_inventory_source(tmp_path)
    playbook = tmp_path / "playbook.yaml"
    playbook.write_text(PLAYBOOK_ON_ALL_HOSTS)
    callback = responses.post(TEST_CALLBACK_URL)
    run_playbook_proc_task(
        "job-id", str(playbook), {}, str(source), TEST_CALLBACK_URL, None, progress_is_incremental=True
    )

    output = json.loads(callback.calls[0].request.body)["output"]
    assert not (tmp_path / "script-was-executed").exists()
    assert not any("host-read-from-file" in line for line in output), output
    assert any(f"ran against {source}" in line for line in output), output
