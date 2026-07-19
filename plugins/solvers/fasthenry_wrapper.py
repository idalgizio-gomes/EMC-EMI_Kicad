"""
Wrapper para o FastHenry2 (MIT, ver RESEARCH.md secao 2) — gera um ficheiro
de geometria .inp a partir de uma lista de condutores retangulares, corre o
binario como processo externo (nunca in-process, ver process_runner.py), e
faz parsing da matriz de impedancia Zc.mat resultante em indutancia propria
e mutua entre condutores (a feature "acoplamento indutivo / crosstalk
indutivo" do plugin).

Formato .inp: sintaxe NIHTMLtext padrao do FastHenry2 (.units, .default, N,
E, .external, .freq, .end) — documentada no manual do FastHenry2.
Formato Zc.mat: verificado contra um exemplo real publicado (2 condutores,
0.1592 Hz) - cabecalho "Impedance matrix for frequency = <f>" (SEM sufixo
de unidade), seguido de uma linha "<N> x <N>" ignorada, seguida de N linhas
com N valores complexos no formato "<re> +<im>j" ou "<re> <im>j" cada. O
parser extrai os numeros por regex (o sufixo "j" nao faz parte do padrao
numerico, por isso e ignorado sem quebrar o pairing re/im) e tolera tanto
a presenca como a ausencia de um sufixo "Hz" no cabecalho.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .process_runner import ProcessResult, run_solver

FASTHENRY_CANDIDATES = ["fasthenry2", "fasthenry", "FastHenry2", "FastHenry"]

# Binario de consola incluido com o plugin (compilado a partir do codigo-fonte
# MIT oficial, ver README/SUPPORT_AUTOMATION.md) - o instalador GUI oficial da
# FastFieldSolvers para Windows nao aceita argumentos de linha de comandos
# desde 2004, por isso nao pode ser usado por este wrapper mesmo que esteja
# no PATH do utilizador (ver process_runner.find_executable()).
BUNDLED_SOLVERS_DIR = Path(__file__).resolve().parent / "bin"

# Condutividade do cobre em S/m (unidades SI) — usada como omissao para
# .default sigma= no .inp, independentemente da unidade de comprimento
# escolhida por .units (FastHenry interpreta sigma sempre em 1/(ohm*m)).
COPPER_SIGMA_S_PER_M = 5.8e7


@dataclass
class Conductor:
    """Um condutor retilineo de seccao retangular, em milimetros."""

    name: str
    start_mm: tuple[float, float, float]
    end_mm: tuple[float, float, float]
    width_mm: float
    height_mm: float
    sigma_s_per_m: float = COPPER_SIGMA_S_PER_M


@dataclass
class FrequencyImpedance:
    frequency_hz: float
    # matriz N x N de impedancia complexa Z = R + jwL, em ohm.
    z_matrix: list[list[complex]]


@dataclass
class CouplingResult:
    conductor_names: list[str]
    frequencies: list[FrequencyImpedance] = field(default_factory=list)

    def self_inductance_h(self, frequency_hz: float) -> list[float]:
        """Indutancia propria (H) de cada condutor a uma dada frequencia."""
        block = self._block_at(frequency_hz)
        omega = 2 * math.pi * frequency_hz
        return [block.z_matrix[i][i].imag / omega for i in range(len(self.conductor_names))]

    def mutual_inductance_h(self, frequency_hz: float) -> list[list[float]]:
        """Indutancia mutua (H) entre cada par de condutores."""
        block = self._block_at(frequency_hz)
        omega = 2 * math.pi * frequency_hz
        n = len(self.conductor_names)
        return [[block.z_matrix[i][j].imag / omega for j in range(n)] for i in range(n)]

    def coupling_coefficient(self, frequency_hz: float, i: int, j: int) -> float:
        """k = M_ij / sqrt(L_ii * L_jj) — 0 (sem acoplamento) a 1 (total)."""
        l_self = self.self_inductance_h(frequency_hz)
        m = self.mutual_inductance_h(frequency_hz)
        denom = math.sqrt(l_self[i] * l_self[j])
        return m[i][j] / denom if denom else 0.0

    def _block_at(self, frequency_hz: float) -> FrequencyImpedance:
        for block in self.frequencies:
            if math.isclose(block.frequency_hz, frequency_hz, rel_tol=1e-6):
                return block
        raise ValueError(f"No impedance data for frequency={frequency_hz} Hz")


def generate_inp(conductors: list[Conductor], frequency_hz: float) -> str:
    """Gera o conteudo textual de um ficheiro .inp do FastHenry2 para os
    `conductors` dados, com uma unica porta externa por condutor (entre o
    seu no inicial e final) e uma unica frequencia de analise."""
    if not conductors:
        raise ValueError("generate_inp() requires at least one conductor")

    lines = [
        "* EMC/EMI Analyzer - generated FastHenry2 input",
        f"* {len(conductors)} conductor(s)",
        ".units MM",
        f".default sigma={COPPER_SIGMA_S_PER_M:g}",
        "",
    ]

    node_lines = []
    element_lines = []
    external_lines = []

    for idx, cond in enumerate(conductors, start=1):
        n_start = f"N{idx}a"
        n_end = f"N{idx}b"
        sx, sy, sz = cond.start_mm
        ex, ey, ez = cond.end_mm
        node_lines.append(f"{n_start} x={sx:g} y={sy:g} z={sz:g}")
        node_lines.append(f"{n_end} x={ex:g} y={ey:g} z={ez:g}")
        element_lines.append(
            f"E{idx} {n_start} {n_end} w={cond.width_mm:g} h={cond.height_mm:g} "
            f"sigma={cond.sigma_s_per_m:g}"
        )
        external_lines.append(f".external {n_start} {n_end}")

    lines.extend(node_lines)
    lines.append("")
    lines.extend(element_lines)
    lines.append("")
    lines.extend(external_lines)
    lines.append("")
    lines.append(f".freq fmin={frequency_hz:g} fmax={frequency_hz:g} ndec=1")
    lines.append("")
    lines.append(".end")
    lines.append("")

    return "\n".join(lines)


_FREQ_HEADER_RE = re.compile(
    r"Impedance matrix for frequency\s*=\s*([0-9.eE+\-]+)(?:\s*Hz)?", re.IGNORECASE
)
_NUMBER_RE = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def parse_zc_matrix(text: str, conductor_count: int) -> list[FrequencyImpedance]:
    """Faz parsing do conteudo do Zc.mat produzido pelo FastHenry2 (ver nota
    de formato no topo do ficheiro) em blocos por frequencia, cada um com
    uma matriz `conductor_count` x `conductor_count` de impedancia complexa.
    """
    blocks: list[FrequencyImpedance] = []
    lines = text.splitlines()

    i = 0
    while i < len(lines):
        header_match = _FREQ_HEADER_RE.search(lines[i])
        if not header_match:
            i += 1
            continue

        frequency_hz = float(header_match.group(1))
        i += 1

        matrix: list[list[complex]] = []
        while len(matrix) < conductor_count and i < len(lines):
            row_text = lines[i].strip()
            i += 1
            if not row_text:
                continue
            numbers = [float(n) for n in _NUMBER_RE.findall(row_text)]
            if len(numbers) < 2 * conductor_count:
                continue
            row = [
                complex(numbers[2 * c], numbers[2 * c + 1]) for c in range(conductor_count)
            ]
            matrix.append(row)

        if len(matrix) != conductor_count:
            raise ValueError(
                f"Zc.mat parse error: expected {conductor_count} rows for frequency "
                f"{frequency_hz} Hz, got {len(matrix)}"
            )

        blocks.append(FrequencyImpedance(frequency_hz=frequency_hz, z_matrix=matrix))

    if not blocks:
        raise ValueError("Zc.mat parse error: no 'Impedance matrix for frequency' block found")

    return blocks


def run_fasthenry(
    conductors: list[Conductor],
    frequency_hz: float,
    *,
    work_dir: str | Path,
    configured_path: str | None = None,
    timeout: float = 120.0,
) -> CouplingResult:
    """Escreve o .inp, corre o FastHenry2 em `work_dir`, le e faz parsing do
    Zc.mat resultante. Levanta SolverNotFoundError/SolverExecutionError/
    SolverTimeoutError (ver process_runner.py) em vez de fingir sucesso se o
    binario nao existir ou falhar."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    inp_path = work_dir / "problem.inp"
    inp_path.write_text(generate_inp(conductors, frequency_hz), encoding="utf-8")

    result: ProcessResult = run_solver(
        FASTHENRY_CANDIDATES,
        [str(inp_path)],
        cwd=work_dir,
        timeout=timeout,
        configured_path=configured_path,
        bundled_dir=BUNDLED_SOLVERS_DIR,
    )

    zc_path = work_dir / "Zc.mat"
    if not zc_path.is_file():
        raise FileNotFoundError(
            f"{result.executable} ran but did not produce {zc_path} "
            "(check stdout/stderr of the solver run)"
        )

    blocks = parse_zc_matrix(zc_path.read_text(encoding="utf-8"), len(conductors))
    return CouplingResult(
        conductor_names=[c.name for c in conductors],
        frequencies=blocks,
    )
