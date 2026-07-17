"""
Dialogo principal do EMC/EMI Analyzer (wx.Dialog escrito a mao, seguindo o
estilo do LibForge — libforge_gui.py — em vez de gerado por wxFormBuilder).

v1: geometria de condutores introduzida manualmente numa grelha editavel
(largura, comprimento, altura sobre o plano de massa, posicao Y) em vez de
extraida ao vivo da placa via pcbnew/kicad-python — extracao de geometria
real da PCB fica marcada como funcionalidade de seguimento (ver
RESEARCH.md, "Proximos passos"), nao bloqueia este primeiro slice.

AnalysisThread copia o padrao PluginThread do LibForge (impart_action.py):
o calculo do FastHenry2 corre numa thread de fundo, nunca no thread da GUI,
e o resultado e sempre marshalled de volta via wx.CallAfter.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from threading import Thread
from typing import Callable

import wx
import wx.grid

try:
    from .i18n import _
    from .solvers.fasthenry_wrapper import Conductor, CouplingResult, run_fasthenry
    from .solvers.process_runner import SolverExecutionError, SolverNotFoundError, SolverTimeoutError
    from .theme import ThemeManager, ThemeMode
except ImportError:
    from i18n import _  # type: ignore[import-not-found,no-redef]
    from solvers.fasthenry_wrapper import (  # type: ignore[import-not-found,no-redef]
        Conductor,
        CouplingResult,
        run_fasthenry,
    )
    from solvers.process_runner import (  # type: ignore[import-not-found,no-redef]
        SolverExecutionError,
        SolverNotFoundError,
        SolverTimeoutError,
    )
    from theme import ThemeMode  # type: ignore[import-not-found,no-redef]
    from theme import ThemeManager  # type: ignore[import-not-found,no-redef]

# Espessura de cobre standard (1 oz/ft^2), em mm — v1 nao expoe esta
# grandeza como campo editavel na grelha (ver COL_HEIGHT: e a altura do
# condutor sobre o plano de massa, um parametro fisico distinto da
# espessura de cobre, e os dois nao podem ser confundidos/derivados um do
# outro).
DEFAULT_COPPER_THICKNESS_MM = 0.035

COL_NAME, COL_WIDTH, COL_LENGTH, COL_HEIGHT, COL_Y = range(5)
_GRID_COLUMNS = [
    _("Nome"),
    _("Largura (mm)"),
    _("Comprimento (mm)"),
    _("Altura sobre GND (mm)"),
    _("Posicao Y (mm)"),
]

_DEFAULT_ROWS = [
    ("T1", "0.2", "20", "0.035", "0"),
    ("T2", "0.2", "20", "0.035", "0.5"),
]


class AnalysisThread(Thread):
    """Corre run_fasthenry() fora do thread da GUI. Padrao copiado de
    PluginThread (LibForge/impart_action.py) — nunca toca em widgets wx
    diretamente, so via wx.CallAfter(on_done, ...)."""

    def __init__(
        self,
        on_done: Callable[[CouplingResult | None, Exception | None], None],
        conductors: list[Conductor],
        frequency_hz: float,
        work_dir: Path,
        configured_path: str | None = None,
    ) -> None:
        Thread.__init__(self)
        self.daemon = True
        self.on_done = on_done
        self.conductors = conductors
        self.frequency_hz = frequency_hz
        self.work_dir = work_dir
        self.configured_path = configured_path
        self.start()

    def run(self) -> None:
        try:
            result = run_fasthenry(
                self.conductors,
                self.frequency_hz,
                work_dir=self.work_dir,
                configured_path=self.configured_path,
            )
        except Exception as exc:  # noqa: BLE001 - marshalled to GUI thread, never swallowed
            wx.CallAfter(self.on_done, None, exc)
            return
        wx.CallAfter(self.on_done, result, None)


def _solver_error_message(exc: Exception) -> str:
    """Mensagem honesta e acionavel por tipo de erro — nunca finge que o
    solver correu (ver process_runner.py / principio "sem funcionalidade
    falsa" desta sessao)."""
    if isinstance(exc, SolverNotFoundError):
        candidates = ", ".join(exc.candidates)
        return _(
            "FastHenry2 nao encontrado (procurado: {candidates}).\n\n"
            "Instala-o e adiciona-o ao PATH, ou configura o caminho do "
            "executavel nas Definicoes."
        ).format(candidates=candidates)
    if isinstance(exc, SolverTimeoutError):
        return _(
            "O FastHenry2 nao respondeu dentro do tempo limite ({timeout:g}s). "
            "Verifica se a geometria introduzida e valida."
        ).format(timeout=exc.timeout)
    if isinstance(exc, SolverExecutionError):
        return _(
            "O FastHenry2 terminou com um erro (codigo {code}):\n\n{stderr}"
        ).format(code=exc.returncode, stderr=(exc.stderr or exc.stdout).strip()[:800])
    return _("Erro inesperado ao correr o FastHenry2:\n\n{error}").format(error=str(exc))


class EMCEMIGUI(wx.Dialog):
    def __init__(self, parent: wx.Window | None) -> None:
        wx.Dialog.__init__(
            self,
            parent,
            id=wx.ID_ANY,
            title=_("EMC/EMI Analyzer"),
            pos=wx.DefaultPosition,
            size=wx.Size(720, 560),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.BORDER_DEFAULT,
        )
        self.SetSizeHints(wx.Size(560, 420), wx.DefaultSize)
        self.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))

        self._analysis_thread: AnalysisThread | None = None

        root = wx.BoxSizer(wx.VERTICAL)

        intro = wx.StaticText(
            self,
            label=_(
                "Introduz a geometria dos condutores a analisar (indutancia "
                "propria e mutua / acoplamento indutivo via FastHenry2)."
            ),
        )
        intro.Wrap(680)
        root.Add(intro, 0, wx.ALL, 8)

        root.Add(self._build_input_grid(), 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        root.Add(self._build_row_buttons(), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        root.Add(self._build_frequency_row(), 0, wx.EXPAND | wx.ALL, 8)
        root.Add(self._build_calculate_row(), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        results_label = wx.StaticText(self, label=_("Resultados (indutancia mutua / acoplamento):"))
        root.Add(results_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        root.Add(self._build_results_list(), 1, wx.EXPAND | wx.ALL, 8)

        close_sizer = wx.StdDialogButtonSizer()
        close_btn = wx.Button(self, wx.ID_CLOSE)
        close_sizer.AddButton(close_btn)
        close_sizer.Realize()
        root.Add(close_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 8)

        close_btn.Bind(wx.EVT_BUTTON, lambda _evt: self.EndModal(wx.ID_CLOSE))
        accel = wx.AcceleratorTable([(wx.ACCEL_NORMAL, wx.WXK_ESCAPE, wx.ID_CLOSE)])
        self.SetAcceleratorTable(accel)

        self.SetSizerAndFit(root)

        self.theme_manager = ThemeManager(self, ThemeMode.SYSTEM)
        self.theme_manager.set_mode(ThemeMode.SYSTEM)

    # -- construcao dos widgets -------------------------------------------------

    def _build_input_grid(self) -> wx.grid.Grid:
        grid = wx.grid.Grid(self, wx.ID_ANY)
        grid.CreateGrid(len(_DEFAULT_ROWS), len(_GRID_COLUMNS))
        for col, label in enumerate(_GRID_COLUMNS):
            grid.SetColLabelValue(col, label)
        for row, values in enumerate(_DEFAULT_ROWS):
            for col, value in enumerate(values):
                grid.SetCellValue(row, col, value)
        grid.SetRowLabelSize(30)
        grid.AutoSizeColumns()
        self.input_grid = grid
        return grid

    def _build_row_buttons(self) -> wx.BoxSizer:
        row = wx.BoxSizer(wx.HORIZONTAL)
        add_btn = wx.Button(self, wx.ID_ANY, _("Adicionar condutor"))
        remove_btn = wx.Button(self, wx.ID_ANY, _("Remover ultimo"))
        add_btn.Bind(wx.EVT_BUTTON, self._on_add_row)
        remove_btn.Bind(wx.EVT_BUTTON, self._on_remove_row)
        row.Add(add_btn, 0, wx.RIGHT, 6)
        row.Add(remove_btn, 0)
        return row

    def _build_frequency_row(self) -> wx.BoxSizer:
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self, label=_("Frequencia de analise (Hz):")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.frequency_ctrl = wx.TextCtrl(self, value="1e6")
        row.Add(self.frequency_ctrl, 1)
        return row

    def _build_calculate_row(self) -> wx.BoxSizer:
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.calc_button = wx.Button(self, wx.ID_ANY, _("Calcular"))
        self.calc_button.Bind(wx.EVT_BUTTON, self._on_calculate)
        self.status_label = wx.StaticText(self, label="")
        row.Add(self.calc_button, 0, wx.RIGHT, 8)
        row.Add(self.status_label, 1, wx.ALIGN_CENTER_VERTICAL)
        return row

    def _build_results_list(self) -> wx.ListCtrl:
        results = wx.ListCtrl(self, wx.ID_ANY, style=wx.LC_REPORT | wx.BORDER_SUNKEN)
        results.InsertColumn(0, _("Par de condutores"), width=160)
        results.InsertColumn(1, _("Indutancia mutua (nH)"), width=180)
        results.InsertColumn(2, _("Coeficiente de acoplamento k"), width=200)
        self.results_list = results
        return results

    # -- handlers -----------------------------------------------------------

    def _on_add_row(self, _event: wx.CommandEvent) -> None:
        self.input_grid.AppendRows(1)

    def _on_remove_row(self, _event: wx.CommandEvent) -> None:
        rows = self.input_grid.GetNumberRows()
        if rows > 2:
            self.input_grid.DeleteRows(rows - 1, 1)

    def _read_conductors(self) -> list[Conductor]:
        conductors: list[Conductor] = []
        for row in range(self.input_grid.GetNumberRows()):
            name = self.input_grid.GetCellValue(row, COL_NAME).strip()
            if not name:
                continue
            width_mm = float(self.input_grid.GetCellValue(row, COL_WIDTH))
            length_mm = float(self.input_grid.GetCellValue(row, COL_LENGTH))
            height_mm = float(self.input_grid.GetCellValue(row, COL_HEIGHT))
            y_mm = float(self.input_grid.GetCellValue(row, COL_Y))
            conductors.append(
                Conductor(
                    name=name,
                    start_mm=(0.0, y_mm, height_mm),
                    end_mm=(length_mm, y_mm, height_mm),
                    width_mm=width_mm,
                    height_mm=DEFAULT_COPPER_THICKNESS_MM,
                )
            )
        return conductors

    def _on_calculate(self, _event: wx.CommandEvent) -> None:
        if self._analysis_thread is not None:
            return  # analise ja em curso, ignora cliques repetidos

        try:
            conductors = self._read_conductors()
            frequency_hz = float(self.frequency_ctrl.GetValue())
        except ValueError as exc:
            wx.MessageBox(
                _("Geometria invalida: {error}").format(error=str(exc)),
                _("Erro de introducao"),
                wx.OK | wx.ICON_ERROR,
            )
            return

        if len(conductors) < 2:
            wx.MessageBox(
                _("Sao precisos pelo menos 2 condutores para calcular acoplamento."),
                _("Erro de introducao"),
                wx.OK | wx.ICON_ERROR,
            )
            return

        self.calc_button.Disable()
        self.status_label.SetLabel(_("A calcular..."))
        self.results_list.DeleteAllItems()

        work_dir = Path(tempfile.mkdtemp(prefix="emcemi_fasthenry_"))
        self._analysis_thread = AnalysisThread(
            self._on_analysis_done, conductors, frequency_hz, work_dir
        )

    def _on_analysis_done(self, result: CouplingResult | None, error: Exception | None) -> None:
        self._analysis_thread = None
        self.calc_button.Enable()

        if error is not None:
            self.status_label.SetLabel(_("Falhou."))
            wx.MessageBox(_solver_error_message(error), _("Erro no FastHenry2"), wx.OK | wx.ICON_ERROR)
            return

        assert result is not None
        self.status_label.SetLabel(_("Concluido."))
        self._populate_results(result)

    def _populate_results(self, result: CouplingResult) -> None:
        frequency_hz = result.frequencies[0].frequency_hz
        names = result.conductor_names
        n = len(names)
        for i in range(n):
            for j in range(i + 1, n):
                mutual_h = result.mutual_inductance_h(frequency_hz)[i][j]
                k = result.coupling_coefficient(frequency_hz, i, j)
                row_idx = self.results_list.InsertItem(self.results_list.GetItemCount(), f"{names[i]} <-> {names[j]}")
                self.results_list.SetItem(row_idx, 1, f"{mutual_h * 1e9:.4f}")
                self.results_list.SetItem(row_idx, 2, f"{k:.4f}")


def show_emc_gui(parent: wx.Window | None = None) -> None:
    dialog = EMCEMIGUI(parent)
    dialog.ShowModal()
    dialog.Destroy()
