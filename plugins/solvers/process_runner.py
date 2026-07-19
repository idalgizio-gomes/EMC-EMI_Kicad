"""
Wrapper generico para correr solvers externos (FastHenry2, FastCap2/
FasterCap, ngspice) como subprocess, nunca in-process — mantem a licenca
destes binarios (MIT/BSD) completamente desacoplada do codigo deste plugin
por um limite de processo + ficheiro intermedio (ver RESEARCH.md, seccao 4,
sobre a ambiguidade legal de "obra derivada" em ligacao estatica/dinamica
que esta estrategia evita por completo).

Nunca finge que um solver correu com sucesso: executavel em falta ou falha
de execucao levantam excecoes tipadas para o chamador decidir a mensagem
exata (traduzida) a mostrar ao utilizador — nunca um resultado vazio/zero
silencioso que pareca uma analise valida.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class SolverError(Exception):
    """Base de todos os erros de invocacao de solvers externos."""


class SolverNotFoundError(SolverError):
    """Nenhum dos nomes de executavel candidatos foi encontrado no PATH nem
    no caminho configurado explicitamente pelo utilizador."""

    def __init__(self, candidates: list[str], configured_path: str | None = None) -> None:
        self.candidates = candidates
        self.configured_path = configured_path
        super().__init__(
            f"None of {candidates!r} found on PATH"
            + (f" (configured path {configured_path!r} also invalid)" if configured_path else "")
        )


class SolverTimeoutError(SolverError):
    """O processo excedeu o timeout configurado e foi terminado."""

    def __init__(self, executable: str, timeout: float) -> None:
        self.executable = executable
        self.timeout = timeout
        super().__init__(f"{executable!r} timed out after {timeout}s")


class SolverExecutionError(SolverError):
    """O processo correu mas terminou com um codigo de saida != 0."""

    def __init__(self, executable: str, returncode: int, stdout: str, stderr: str) -> None:
        self.executable = executable
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        super().__init__(f"{executable!r} exited with code {returncode}: {stderr.strip()[:500]}")


@dataclass
class ProcessResult:
    executable: str
    returncode: int
    stdout: str
    stderr: str


def find_executable(
    candidates: list[str],
    configured_path: str | None = None,
    bundled_dir: str | Path | None = None,
) -> str:
    """Resolve o caminho real para um dos `candidates` (nomes de executavel
    alternativos para a mesma ferramenta, ex. ["FastCap2", "FasterCap"]).

    Ordem de resolucao: `configured_path` explicito > binario incluido em
    `bundled_dir` > PATH do sistema. O binario incluido tem prioridade sobre
    o PATH deliberadamente: os instaladores oficiais Windows do FastHenry2/
    FastCap2 (FastFieldSolvers) sao GUI-only desde 2004 e nao aceitam
    argumentos de linha de comandos (precisam de Automation/COM) - se um
    utilizador tiver essa pasta no PATH por engano, preferir o binario de
    consola incluido evita ficar bloqueado indefinidamente a espera de uma
    janela GUI que nunca aparece (ver process_runner.py timeout).

    Levanta SolverNotFoundError em vez de devolver None silenciosamente —
    os chamadores nunca podem prosseguir como se um solver tivesse sido
    encontrado quando nao foi."""
    if configured_path:
        configured = Path(configured_path)
        if configured.is_file():
            return str(configured)

    if bundled_dir:
        bundled = Path(bundled_dir)
        for name in candidates:
            for suffix in ("", ".exe"):
                candidate_path = bundled / f"{name}{suffix}"
                if candidate_path.is_file():
                    return str(candidate_path)

    for name in candidates:
        found = shutil.which(name)
        if found:
            return found

    raise SolverNotFoundError(candidates, configured_path)


def run_solver(
    candidates: list[str],
    args: list[str],
    *,
    cwd: str | Path | None = None,
    timeout: float = 120.0,
    configured_path: str | None = None,
    bundled_dir: str | Path | None = None,
) -> ProcessResult:
    """Corre um dos `candidates` com `args`, capturando stdout/stderr.
    Nunca deixa escapar uma excecao nua do subprocess — sempre uma das
    SolverError tipadas acima, para que o codigo da GUI possa decidir a
    mensagem por tipo de erro em vez de fazer parsing de texto livre."""
    executable = find_executable(candidates, configured_path, bundled_dir)

    try:
        completed = subprocess.run(
            [executable, *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise SolverTimeoutError(executable, timeout) from exc
    except OSError as exc:
        # o caminho resolvido deixou de existir/ser executavel entre
        # find_executable() e aqui (ex. permissões, unidade de rede caída).
        raise SolverNotFoundError(candidates, configured_path) from exc

    if completed.returncode != 0:
        raise SolverExecutionError(
            executable, completed.returncode, completed.stdout, completed.stderr
        )

    return ProcessResult(
        executable=executable,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
