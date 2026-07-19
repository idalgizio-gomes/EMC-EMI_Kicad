from __future__ import annotations

import subprocess

import pytest
from solvers.process_runner import (
    ProcessResult,
    SolverExecutionError,
    SolverNotFoundError,
    SolverTimeoutError,
    find_executable,
    run_solver,
)


def test_find_executable_raises_when_nothing_on_path() -> None:
    with pytest.raises(SolverNotFoundError):
        find_executable(["definitely-not-a-real-executable-xyz123"])


def test_find_executable_prefers_configured_path(tmp_path) -> None:
    fake_exe = tmp_path / "fake_solver.exe"
    fake_exe.write_text("not a real binary, just needs to exist")

    resolved = find_executable(["some-name-not-on-path"], configured_path=str(fake_exe))
    assert resolved == str(fake_exe)


def test_find_executable_ignores_configured_path_if_missing(tmp_path) -> None:
    missing = tmp_path / "does_not_exist.exe"
    with pytest.raises(SolverNotFoundError):
        find_executable(["also-not-on-path"], configured_path=str(missing))


def test_find_executable_finds_bundled_binary_before_path(tmp_path, monkeypatch) -> None:
    bundled_dir = tmp_path / "bin"
    bundled_dir.mkdir()
    bundled_exe = bundled_dir / "fasthenry.exe"
    bundled_exe.write_text("fake bundled console binary")

    # simula um "fasthenry" diferente (a build GUI oficial, incompativel)
    # no PATH do sistema - o bundled tem de ganhar mesmo assim.
    monkeypatch.setattr(
        "solvers.process_runner.shutil.which",
        lambda name: r"C:\Users\fake\Tools\FastFieldSolvers\FastHenry2\FastHenry2.exe",
    )

    resolved = find_executable(["fasthenry"], bundled_dir=bundled_dir)
    assert resolved == str(bundled_exe)


def test_find_executable_falls_back_to_path_when_not_bundled(tmp_path, monkeypatch) -> None:
    empty_bundled_dir = tmp_path / "bin"
    empty_bundled_dir.mkdir()
    monkeypatch.setattr(
        "solvers.process_runner.shutil.which", lambda name: r"C:\fake\on_path.exe"
    )

    resolved = find_executable(["fasthenry"], bundled_dir=empty_bundled_dir)
    assert resolved == r"C:\fake\on_path.exe"


def test_find_executable_configured_path_wins_over_bundled(tmp_path) -> None:
    bundled_dir = tmp_path / "bin"
    bundled_dir.mkdir()
    (bundled_dir / "fasthenry.exe").write_text("bundled")
    explicit = tmp_path / "explicit.exe"
    explicit.write_text("explicit override")

    resolved = find_executable(
        ["fasthenry"], configured_path=str(explicit), bundled_dir=bundled_dir
    )
    assert resolved == str(explicit)


def test_run_solver_raises_not_found_for_missing_executable() -> None:
    with pytest.raises(SolverNotFoundError):
        run_solver(["definitely-not-a-real-executable-xyz123"], [])


def test_run_solver_raises_timeout_error(monkeypatch) -> None:
    monkeypatch.setattr("solvers.process_runner.shutil.which", lambda name: r"C:\fake\exe.exe")

    def _raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="fake", timeout=5)

    monkeypatch.setattr("solvers.process_runner.subprocess.run", _raise_timeout)

    with pytest.raises(SolverTimeoutError) as excinfo:
        run_solver(["fake-solver"], ["arg"], timeout=5)
    assert excinfo.value.timeout == 5


def test_run_solver_raises_execution_error_on_nonzero_exit(monkeypatch) -> None:
    monkeypatch.setattr("solvers.process_runner.shutil.which", lambda name: r"C:\fake\exe.exe")

    class _FakeCompleted:
        returncode = 1
        stdout = "some output"
        stderr = "boom: invalid geometry"

    monkeypatch.setattr("solvers.process_runner.subprocess.run", lambda *a, **k: _FakeCompleted())

    with pytest.raises(SolverExecutionError) as excinfo:
        run_solver(["fake-solver"], ["arg"])
    assert excinfo.value.returncode == 1
    assert "boom" in excinfo.value.stderr


def test_run_solver_returns_process_result_on_success(monkeypatch) -> None:
    monkeypatch.setattr("solvers.process_runner.shutil.which", lambda name: r"C:\fake\exe.exe")

    class _FakeCompleted:
        returncode = 0
        stdout = "all good"
        stderr = ""

    monkeypatch.setattr("solvers.process_runner.subprocess.run", lambda *a, **k: _FakeCompleted())

    result = run_solver(["fake-solver"], ["arg"])
    assert isinstance(result, ProcessResult)
    assert result.returncode == 0
    assert result.stdout == "all good"


def test_run_solver_treats_oserror_as_not_found(monkeypatch) -> None:
    """O caminho resolvido pode deixar de ser executavel entre
    find_executable() e a chamada real (permissoes, unidade de rede caida)
    - isto tambem tem de aparecer como SolverNotFoundError, nunca como uma
    OSError nua a rebentar para o chamador."""
    monkeypatch.setattr("solvers.process_runner.shutil.which", lambda name: r"C:\fake\exe.exe")

    def _raise_oserror(*args, **kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr("solvers.process_runner.subprocess.run", _raise_oserror)

    with pytest.raises(SolverNotFoundError):
        run_solver(["fake-solver"], ["arg"])
