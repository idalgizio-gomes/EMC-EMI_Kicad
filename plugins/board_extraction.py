"""
Extracao de geometria REAL de trilhas de cobre da placa PCB atualmente
aberta no KiCad, para popular a grelha de condutores do emc_gui.py em vez
de (ou para alem de) introducao manual.

Abordagem escolhida: `pcbnew` classico (SWIG), importado sempre em runtime
DENTRO das funcoes (nunca a nivel de modulo) — mesmo padrao ja usado e
testado no projeto irmao KiCad-Chat-Assistant (plugins/actions/kicad_tools.py,
funcao `_get_board()`). Motivos:

1. Este plugin ja usa `import pcbnew` a nivel de modulo em
   plugins/__init__.py (o entrypoint classico ActionPlugin so corre dentro
   do processo do KiCad) — manter a mesma familia de API evita misturar
   dois stacks distintos sem necessidade.
2. A IPC API (`kicad-python`/`kipy`) so funciona com o editor de PCB aberto
   e, segundo as notas desta sessao, nao tem modo headless antes do KiCad
   11 — nao ganha nada aqui, porque este Action Plugin so corre de qualquer
   forma dentro do editor de PCB (scope "pcb" em plugin.json). Acrescentar
   IPC seria uma dependencia extra (protobuf-over-socket) sem beneficio
   real, e arriscaria adivinhar nomes de campos da API sem os poder testar
   contra uma placa viva.
3. `pcbnew` classico da acesso direto e sincrono a `GetBoard()`,
   `board.GetTracks()`, `.IsSelected()`, `.GetStart()/.GetEnd()`,
   `.GetWidth()`, sem precisar de um servidor IPC a correr.

`pytest` NAO consegue importar `pcbnew` fora do KiCad (nao esta instalado
no venv de dev) — por isso este modulo faz sempre `import pcbnew` dentro de
funcoes, nunca a nivel de modulo, e todas as funcoes publicas sao
testaveis com um `pcbnew`/board/track falso injetado via
`sys.modules` monkeypatching (ver tests/test_board_extraction.py), seguindo
exatamente o mesmo padrao de teste de kicad_tools.py.

LIMITACAO HONESTA (documentada, nao escondida): a "Altura sobre GND (mm)"
de cada trilha importada (posicao Z acima do plano de massa) fica sempre a
0.0 por omissao. A API classica `pcbnew` SWIG nao da uma forma simples e
estavel entre versoes de percorrer o stackup fisico da placa
(`BOARD_STACKUP_ITEM`) para calcular a que altura real fica uma camada de
cobre acima de um plano de referencia - isso exigiria testar contra uma
placa real com stackup definido, que nao esta disponivel neste ambiente de
desenvolvimento. Em vez de inventar um valor com precisao falsa, o campo
fica a 0.0 (mesmo plano de referencia assumido para todas as trilhas
importadas) e continua a ser uma celula normal e editavel da grelha - o
utilizador pode corrigi-lo manualmente se a geometria entre camadas for
importante para a analise.

Espessura de cobre (grandeza DIFERENTE de "altura sobre GND" - ver o bug
historico documentado em emc_gui.py) continua a ser aplicada
automaticamente por `_read_conductors()` via DEFAULT_COPPER_THICKNESS_MM,
exatamente como para linhas introduzidas manualmente - este modulo nao lhe
toca, e as linhas importadas NUNCA escrevem espessura de cobre na coluna de
"Altura sobre GND" (essa confusao especifica foi o bug corrigido nesta
sessao).

Apenas segmentos retilineos (`PCB_TRACK`) sao extraidos - vias e arcos
(`PCB_VIA`/`PCB_ARC`) sao ignorados porque o modelo `Conductor` do
FastHenry2 wrapper (fasthenry_wrapper.py) so suporta condutores retilineos
entre um ponto inicial e final.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

try:
    from .i18n import _
except ImportError:
    from i18n import _  # type: ignore[import-not-found,no-redef]

# Espessura de cobre standard (1 oz/ft^2), em mm. Fonte de verdade unica -
# emc_gui.py importa esta constante em vez de a redefinir, para nao repetir
# o bug historico (campo reutilizado para posicao E espessura).
DEFAULT_COPPER_THICKNESS_MM = 0.035

# Classes de item que NAO sao segmentos retilineos de trilha - ignoradas ao
# listar. Varios alias porque o valor exato devolvido por GetClass() varia
# entre versoes do KiCad.
_SKIPPED_TRACK_CLASSES = {"PCB_VIA", "VIA", "PCB_ARC", "ARC"}

_T = TypeVar("_T")


class BoardExtractionError(Exception):
    """`pcbnew` indisponivel, ou nenhuma placa aberta no KiCad."""


class NoTracksSelectedError(BoardExtractionError):
    """Nenhuma trilha foi selecionada/encontrada para importar."""


@dataclass
class TrackRecord:
    """Uma trilha de cobre real, com geometria ja convertida para mm."""

    index: int
    net_name: str
    layer_name: str
    width_mm: float
    start_mm: tuple[float, float]
    end_mm: tuple[float, float]
    selected: bool

    @property
    def length_mm(self) -> float:
        """Comprimento euclidiano real (a trilha pode nao estar alinhada
        com nenhum eixo - este valor e sempre exato, ao contrario da
        posicao Y aproximada usada em `records_to_rows`)."""
        dx = self.end_mm[0] - self.start_mm[0]
        dy = self.end_mm[1] - self.start_mm[1]
        return math.hypot(dx, dy)


@dataclass
class ImportedConductorRow:
    """Uma linha pronta a inserir na grelha existente do emc_gui.py, com as
    MESMAS colunas usadas para introducao manual (Nome, Largura,
    Comprimento, Altura sobre GND, Posicao Y). Nao contem espessura de
    cobre - ver nota no topo do modulo."""

    name: str
    width_mm: float
    length_mm: float
    height_mm: float
    y_mm: float


def _safe_call(fn: Callable[[], _T], default: _T) -> _T:
    try:
        return fn()
    except Exception:
        return default


def _pcbnew() -> Any:
    """Importa `pcbnew` em runtime. Nunca a nivel de modulo - ver docstring
    do ficheiro. Levanta BoardExtractionError (nao ImportError cru) se o
    plugin estiver a correr fora do KiCad, com mensagem traduzida e
    acionavel em vez de rebentar."""
    try:
        import pcbnew
    except ImportError as exc:
        raise BoardExtractionError(
            _(
                "pcbnew indisponivel - a importacao de trilhas da placa so "
                "funciona dentro do KiCad, com uma placa aberta."
            )
        ) from exc
    return pcbnew


def get_current_board() -> Any:
    """Devolve a placa (`pcbnew.BOARD`) atualmente aberta no KiCad.
    Levanta BoardExtractionError se `pcbnew` nao estiver disponivel ou se
    nao houver nenhuma placa aberta."""
    pcbnew = _pcbnew()
    board = pcbnew.GetBoard()
    if board is None:
        raise BoardExtractionError(_("Nenhuma placa KiCad esta atualmente aberta."))
    return board


def _to_mm(pcbnew_module: Any, value: float) -> float:
    """Converte um valor em unidades internas do KiCad para mm.

    Preferimos `pcbnew.ToMM()` (a forma recomendada e estavel entre
    versoes) quando disponivel; se nao existir, assumimos unidades internas
    em nanometros (KiCad >=7), que e o valor documentado na skill deste
    projeto (`kicad-plugin-dev/SKILL.md`)."""
    to_mm = getattr(pcbnew_module, "ToMM", None)
    if callable(to_mm):
        return float(to_mm(value))
    return float(value) / 1e6


def list_tracks(board: Any = None) -> list[TrackRecord]:
    """Lista todas as trilhas retilineas de cobre da `board` dada (ou da
    placa atualmente aberta, se omitida), com geometria em mm.

    Vias e arcos sao ignorados (ver docstring do ficheiro). Nunca levanta
    NoTracksSelectedError - uma lista vazia e um resultado valido (placa
    sem trilhas), quem decide se isso e um erro e o chamador."""
    pcbnew = _pcbnew()
    if board is None:
        board = get_current_board()

    records: list[TrackRecord] = []
    for idx, track in enumerate(board.GetTracks()):
        track_class = _safe_call(track.GetClass, "")
        if track_class in _SKIPPED_TRACK_CLASSES:
            continue

        start = track.GetStart()
        end = track.GetEnd()
        width_mm = _to_mm(pcbnew, track.GetWidth())
        start_mm = (_to_mm(pcbnew, start.x), _to_mm(pcbnew, start.y))
        end_mm = (_to_mm(pcbnew, end.x), _to_mm(pcbnew, end.y))
        net_name = _safe_call(track.GetNetname, "")

        get_layer_name = getattr(track, "GetLayerName", None)
        layer_name = _safe_call(get_layer_name, "") if callable(get_layer_name) else ""
        if not layer_name:
            layer_id = _safe_call(track.GetLayer, -1)
            layer_name = _safe_call(lambda: board.GetLayerName(layer_id), str(layer_id))

        selected = bool(_safe_call(track.IsSelected, False))

        records.append(
            TrackRecord(
                index=idx,
                net_name=net_name or "",
                layer_name=layer_name,
                width_mm=width_mm,
                start_mm=start_mm,
                end_mm=end_mm,
                selected=selected,
            )
        )
    return records


def selected_tracks(board: Any = None) -> list[TrackRecord]:
    """Subconjunto de `list_tracks()` ja selecionado no editor de PCB no
    momento da chamada (`.IsSelected()`). Util para pre-marcar o picker com
    o que o utilizador ja tinha escolhido no canvas, sem obrigar a esse
    fluxo (ver TrackPickerDialog em emc_gui.py)."""
    return [r for r in list_tracks(board) if r.selected]


def records_to_rows(
    records: list[TrackRecord], *, name_prefix: str = "Track"
) -> list[ImportedConductorRow]:
    """Converte `TrackRecord`s escolhidos pelo utilizador em linhas prontas
    para a grelha existente.

    Largura e comprimento sao exatos (comprimento euclidiano real). A
    posicao Y e uma APROXIMACAO: assume-se que as trilhas escolhidas correm
    paralelas ao eixo X (o modelo geometrico que a grelha ja usa para
    introducao manual - condutores retilineos ao longo de X, desfasados em
    Y), e usa-se a coordenada Y real do ponto inicial de cada trilha,
    relativa ao minimo do lote (para preservar o espacamento relativo entre
    as trilhas escolhidas). Para trilhas com outra orientacao/angulo isto e
    uma aproximacao - o utilizador pode e deve corrigir a celula
    manualmente na grelha depois de importar.

    Levanta NoTracksSelectedError se `records` estiver vazio - e o
    ponto onde a GUI decide mostrar uma mensagem honesta em vez de inserir
    zero linhas silenciosamente."""
    if not records:
        raise NoTracksSelectedError(_("Nenhuma trilha selecionada na placa."))

    min_y = min(r.start_mm[1] for r in records)
    rows: list[ImportedConductorRow] = []
    for i, r in enumerate(records, start=1):
        name = r.net_name.strip() if r.net_name and r.net_name.strip() else f"{name_prefix}{i}"
        rows.append(
            ImportedConductorRow(
                name=name,
                width_mm=r.width_mm,
                length_mm=r.length_mm,
                height_mm=0.0,
                y_mm=r.start_mm[1] - min_y,
            )
        )
    return rows
