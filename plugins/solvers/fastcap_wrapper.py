"""
Wrapper para o FastCap2/FasterCap (familia FastFieldSolvers, ver
RESEARCH.md secao 2 — licenca MIT no master original, variante Whiteley
Research marcada como "a confirmar" antes de distribuir binarios, nunca
código) — gera geometria de painel a partir de uma lista de condutores
retangulares planos, corre o binario como processo externo, e faz parsing
da matriz de capacitancia resultante (a feature "acoplamento capacitivo"
do plugin).

Formato de geometria: sintaxe "quickif" do FastCap2 (ficheiro de lista
`.lst` referenciando um ficheiro `.qui` por condutor, cada um com um unico
painel quadrilateral `Q <id> x1 y1 z1 ... x4 y4 z4`). O proprio ficheiro
`.lst` usa uma sintaxe distinta da do `.qui` — cada condutor e uma linha
`C <ficheiro> <permitividade> <tx> <ty> <tz>` — verificada contra o codigo
fonte original (src/input.c) e contra uma execucao real do binario de
consola compilado a partir do branch `master` do repositorio MIT.
Formato de saida: verificado contra um exemplo real publicado - bloco
"CAPACITANCE MATRIX, <unidade>" impresso no stdout do FastCap2 (a unidade
faz parte do proprio cabecalho e varia por versao/flags: nanofarads,
picofarads ou femtofarads), seguido de uma linha de nomes de coluna e uma
linha por condutor com o seu nome e os valores da matriz. Como a unidade
nao e fixa entre versoes, o parser LE-A do cabecalho em vez de a assumir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .process_runner import ProcessResult, run_solver

FASTCAP_CANDIDATES = ["fastcap", "fastcap2", "FastCap2", "FasterCap", "fastercap"]

# Ver nota identica em fasthenry_wrapper.py: preferir sempre o binario de
# consola incluido com o plugin ao invés de um que esteja no PATH, porque o
# instalador GUI oficial da FastFieldSolvers para Windows nao aceita
# argumentos de linha de comandos desde 2004 (precisa de Automation/COM).
BUNDLED_SOLVERS_DIR = Path(__file__).resolve().parent / "bin"


@dataclass
class PlateConductor:
    """Um condutor plano retangular (placa), em milimetros, paralelo ao
    plano XY a uma dada altura `z_mm` (ex. altura sobre o plano de massa)."""

    name: str
    x_mm: float
    y_mm: float
    z_mm: float
    length_mm: float
    width_mm: float

    def corners_mm(self) -> list[tuple[float, float, float]]:
        """4 vertices do retangulo, ordenados para formarem um painel
        quadrilateral valido (sentido consistente, sem auto-intersecao)."""
        hl, hw = self.length_mm / 2, self.width_mm / 2
        return [
            (self.x_mm - hl, self.y_mm - hw, self.z_mm),
            (self.x_mm + hl, self.y_mm - hw, self.z_mm),
            (self.x_mm + hl, self.y_mm + hw, self.z_mm),
            (self.x_mm - hl, self.y_mm + hw, self.z_mm),
        ]


@dataclass
class CapacitanceResult:
    conductor_names: list[str]
    # matriz N x N de capacitancia em Farad (diagonal = capacitancia propria
    # para terra/referencia, fora da diagonal = capacitancia mutua/acoplamento).
    c_matrix_f: list[list[float]]

    def mutual_capacitance_f(self, i: int, j: int) -> float:
        return self.c_matrix_f[i][j]


def _panel_file_name(index: int) -> str:
    return f"cond_{index}.qui"


def generate_panel_file(conductor: PlateConductor) -> str:
    """Ficheiro `.qui` (quickif) com um unico painel quadrilateral
    representando `conductor`."""
    x1, y1, z1 = conductor.corners_mm()[0]
    x2, y2, z2 = conductor.corners_mm()[1]
    x3, y3, z3 = conductor.corners_mm()[2]
    x4, y4, z4 = conductor.corners_mm()[3]
    return (
        f"0 EMC/EMI Analyzer - conductor {conductor.name}\n"
        f"Q 1 {x1:g} {y1:g} {z1:g} {x2:g} {y2:g} {z2:g} "
        f"{x3:g} {y3:g} {z3:g} {x4:g} {y4:g} {z4:g}\n"
    )


def generate_list_file(conductors: list[PlateConductor]) -> str:
    """Ficheiro de lista `.lst` que referencia um `.qui` por condutor.

    Sintaxe verificada contra o codigo fonte original do FastCap2
    (read_list_file() em src/input.c, testado com o binario de consola
    real compilado a partir do branch `master` do repositorio MIT): uma
    linha de condutor e `C <ficheiro> <permitividade relativa exterior>
    <tx> <ty> <tz>` — NAO `Q <ficheiro>` (o prefixo `Q` so e valido dentro
    do proprio ficheiro .qui, para uma linha de painel; usado aqui como
    prefixo do .lst produzia sempre o erro `bad line format` do binario).
    Linhas de comentario tem de comecar por `%`, `*` ou `#`; um `0` inicial
    (o prefixo de comentario valido dentro de um .qui) NAO e reconhecido
    aqui e tambem produzia esse mesmo erro."""
    lines = ["* EMC/EMI Analyzer - FastCap2 problem file"]
    for idx in range(len(conductors)):
        lines.append(f"C {_panel_file_name(idx)} 1.0 0 0 0")
    lines.append("")
    return "\n".join(lines)


_MATRIX_HEADER_RE = re.compile(
    r"CAPACITANCE MATRIX\s*,?\s*([a-zA-Z]*farads?)?", re.IGNORECASE
)
_NUMBER_RE = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")

# Multiplicador para converter cada unidade declarada no cabeçalho para
# Farad (SI) — a unidade nao e fixa entre versoes/flags do FastCap2/
# FasterCap, por isso e sempre lida do texto em vez de assumida.
_UNIT_MULTIPLIERS_TO_FARAD = {
    "femtofarad": 1e-15,
    "femtofarads": 1e-15,
    "picofarad": 1e-12,
    "picofarads": 1e-12,
    "nanofarad": 1e-9,
    "nanofarads": 1e-9,
    "microfarad": 1e-6,
    "microfarads": 1e-6,
    "farad": 1.0,
    "farads": 1.0,
}
_DEFAULT_UNIT_MULTIPLIER = _UNIT_MULTIPLIERS_TO_FARAD["picofarad"]


def parse_capacitance_matrix(text: str, conductor_names: list[str]) -> CapacitanceResult:
    """Faz parsing do bloco 'CAPACITANCE MATRIX[, <unidade>]' do stdout do
    FastCap2 (ver nota de formato no topo do ficheiro) numa matriz NxN em
    Farad. A unidade declarada no cabeçalho é lida e usada para a
    conversão; se o cabeçalho não declarar unidade explícita, assume-se
    picofarad (a omissão mais comum em builds antigos do FastCap2)."""
    lines = text.splitlines()
    n = len(conductor_names)

    header_idx = None
    unit_multiplier = _DEFAULT_UNIT_MULTIPLIER
    for i, line in enumerate(lines):
        header_match = _MATRIX_HEADER_RE.search(line)
        if header_match:
            header_idx = i
            unit_text = (header_match.group(1) or "").lower()
            if unit_text in _UNIT_MULTIPLIERS_TO_FARAD:
                unit_multiplier = _UNIT_MULTIPLIERS_TO_FARAD[unit_text]
            break
    if header_idx is None:
        raise ValueError("parse_capacitance_matrix: 'CAPACITANCE MATRIX' header not found")

    # A linha imediatamente a seguir ao cabecalho é a linha de nomes de
    # coluna — ignorada aqui (usamos a ordem de `conductor_names`, que é a
    # mesma ordem em que os ficheiros .qui foram gerados/submetidos).
    data_start = header_idx + 2

    rows: list[list[float]] = []
    for line in lines[data_start:]:
        stripped = line.strip()
        if not stripped:
            if rows:
                break
            continue
        numbers = [float(match) for match in _NUMBER_RE.findall(stripped)]
        # a primeira "palavra" da linha é o nome do condutor, mas como pode
        # conter digitos (ex. "cond_0"), filtramos exigindo exatamente `n`
        # valores numericos no fim da linha.
        if len(numbers) < n:
            continue
        row_native = numbers[-n:]
        rows.append([value * unit_multiplier for value in row_native])
        if len(rows) == n:
            break

    if len(rows) != n:
        raise ValueError(
            f"parse_capacitance_matrix: expected {n} rows, parsed {len(rows)}"
        )

    return CapacitanceResult(conductor_names=list(conductor_names), c_matrix_f=rows)


def run_fastcap(
    conductors: list[PlateConductor],
    *,
    work_dir: str | Path,
    configured_path: str | None = None,
    timeout: float = 120.0,
) -> CapacitanceResult:
    """Escreve os ficheiros .qui/.lst, corre o FastCap2/FasterCap em
    `work_dir`, e faz parsing da matriz de capacitancia do stdout. Levanta
    SolverNotFoundError/SolverExecutionError/SolverTimeoutError (ver
    process_runner.py) em vez de fingir sucesso se o binario nao existir ou
    falhar."""
    if not conductors:
        raise ValueError("run_fastcap() requires at least one conductor")

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    for idx, cond in enumerate(conductors):
        panel_path = work_dir / _panel_file_name(idx)
        panel_path.write_text(generate_panel_file(cond), encoding="utf-8")

    list_path = work_dir / "problem.lst"
    list_path.write_text(generate_list_file(conductors), encoding="utf-8")

    # A lista de superficies e passada com a flag `-l`, colada ao caminho
    # no MESMO argumento (`-l<ficheiro>`, sem espaco) - confirmado no
    # parser de linha de comandos original (input.c, parse_command_line():
    # `argv[i][1] == 'l'` -> `*surf_list_file = &(argv[i][2])`) e no texto
    # de "Usage" impresso pelo proprio binario. Um argumento posicional
    # sem esta flag e interpretado como um ficheiro de painel unico (nao
    # como lista), o que faz o FastCap2 tentar ler o .lst como se fosse
    # geometria quickif e falhar.
    result: ProcessResult = run_solver(
        FASTCAP_CANDIDATES,
        [f"-l{list_path}"],
        cwd=work_dir,
        timeout=timeout,
        configured_path=configured_path,
        bundled_dir=BUNDLED_SOLVERS_DIR,
    )

    return parse_capacitance_matrix(result.stdout, [c.name for c in conductors])
