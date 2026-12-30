import subprocess
from unittest.mock import Mock

import pytest

from scripts.test_postgres import main, require_local_docker


def test_runner_rejects_remote_docker_without_contacting_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="local Docker socket"):
        require_local_docker({"DOCKER_HOST": "tcp://remote.example:2376"})
    run.assert_not_called()


def test_runner_inspects_context_endpoint_before_starting_containers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout="ssh://remote.example\n"))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="local Docker socket"):
        require_local_docker({"DOCKER_CONTEXT": "remote"})
    assert run.call_args.args[0][:3] == ["docker", "context", "inspect"]


def test_runner_does_not_clean_up_a_rejected_remote_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote.example:2376")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    assert main() == 1
    run.assert_not_called()


@pytest.mark.parametrize(
    ("args", "pytest_args"),
    [
        (["-q"], ["-m", "postgres", "-q"]),
        (["--all", "--cov"], ["--cov"]),
    ],
)
def test_runner_selects_suite_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, args: list[str], pytest_args: list[str]
) -> None:
    monkeypatch.setenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    run = Mock(
        side_effect=[
            subprocess.CompletedProcess([], 0),
            subprocess.CompletedProcess([], 0, stdout="127.0.0.1:54321\n"),
            subprocess.CompletedProcess([], 0),
            subprocess.CompletedProcess([], 0),
        ]
    )
    monkeypatch.setattr(subprocess, "run", run)
    assert main(args) == 0
    pytest_call = run.call_args_list[2]
    assert pytest_call.args[0][1:] == ["-m", "pytest", *pytest_args]
    environment = pytest_call.kwargs["env"]
    assert environment["APP_ENV"] == "test"
    assert environment["TEMPLATE_TEST_POSTGRES_PORT"] == "54321"
    assert environment["TEMPLATE_TEST_PROJECT"].startswith("template-api-test-")
    assert environment["TEMPLATE_TEST_PASSWORD"]
    assert "down" in run.call_args_list[3].args[0]
