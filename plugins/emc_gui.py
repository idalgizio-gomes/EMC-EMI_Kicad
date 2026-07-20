"""
Dialogo principal do EMC/EMI Analyzer (wx.Dialog escrito a mao, seguindo o
estilo do LibForge — libforge_gui.py — em vez de gerado por wxFormBuilder).

v1 introduzia geometria de condutores SO manualmente numa grelha editavel
(largura, comprimento, altura sobre o plano de massa, posicao Y). Esta
versao acrescenta importacao de geometria REAL a partir da placa aberta no
KiCad (botao "Importar da placa", ver board_extraction.py) sem remover a
introducao manual - continua a ser a opcao de recurso/override para
geometria hipotetica que nao existe na placa. As linhas importadas usam as
MESMAS colunas da grelha, por isso o resto do pipeline (frequencia,
"Calcular", FastHenry2, resultados) nao muda nada.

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
import wx.adv
import wx.grid

try:
    from . import board_extraction
    from .board_extraction import DEFAULT_COPPER_THICKNESS_MM, ImportedConductorRow, TrackRecord
    from .i18n import _
    from .solvers.fasthenry_wrapper import Conductor, CouplingResult, run_fasthenry
    from .solvers.process_runner import SolverExecutionError, SolverNotFoundError, SolverTimeoutError
    from .theme import ThemeManager, ThemeMode, apply_dark_titlebar, apply_theme
except ImportError:
    import board_extraction  # type: ignore[import-not-found,no-redef]
    from board_extraction import (  # type: ignore[import-not-found,no-redef]
        DEFAULT_COPPER_THICKNESS_MM,
        ImportedConductorRow,
        TrackRecord,
    )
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
    from theme import apply_dark_titlebar, apply_theme  # type: ignore[import-not-found,no-redef]

# NOTA: DEFAULT_COPPER_THICKNESS_MM (espessura de cobre, 1 oz/ft^2) vive em
# board_extraction.py agora - fonte de verdade unica, reutilizada tanto por
# _read_conductors() aqui como pela importacao de placa. Continua a ser uma
# grandeza fisica DISTINTA da coluna COL_HEIGHT da grelha (altura do
# condutor sobre o plano de massa) - nunca confundir/derivar uma da outra
# (bug historico ja corrigido nesta sessao).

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


class TrackPickerDialog(wx.Dialog):
    """Lista as trilhas de cobre da placa atualmente aberta (net, camada,
    largura) para o utilizador escolher quais importar.

    Escolha de design: consulta o estado da placa NO MOMENTO em que este
    dialogo abre (nao exige pre-selecao no editor de PCB antes de invocar o
    plugin) - mais robusto ao fluxo real de uso de um dialogo modal (o
    utilizador pode abrir o EMC/EMI Analyzer, decidir so depois "afinal
    quero importar da placa", e nessa altura a selecao no editor pode ja
    ter mudado). Trilhas ja selecionadas no editor de PCB aparecem
    pre-marcadas na lista, para quem preferir esse fluxo classico
    (selecionar no canvas, depois correr o plugin) continuar a funcionar
    sem cliques extra.

    Botoes "Selecionar todos"/"Desmarcar todos" seguem a recomendacao desta
    sessao para checklists longas (skill kicad-plugin-dev, Passo 8) - nao
    assumir que o utilizador vai marcar trilha a trilha numa placa com
    dezenas delas."""

    def __init__(self, parent: wx.Window | None, records: list[TrackRecord]) -> None:
        wx.Dialog.__init__(
            self,
            parent,
            id=wx.ID_ANY,
            title=_("Selecionar trilhas da placa"),
            size=wx.Size(560, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._records = records

        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(
            wx.StaticText(self, label=_("Escolhe as trilhas a importar para a grelha:")),
            0,
            wx.ALL,
            8,
        )

        labels = [
            _("{net} - {layer} - {width:.3f} mm").format(
                net=r.net_name or _("(sem net)"), layer=r.layer_name, width=r.width_mm
            )
            for r in records
        ]
        self.checklist = wx.CheckListBox(self, wx.ID_ANY, choices=labels)
        for i, r in enumerate(records):
            self.checklist.Check(i, r.selected)
        root.Add(self.checklist, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        select_row = wx.BoxSizer(wx.HORIZONTAL)
        select_all_btn = wx.Button(self, wx.ID_ANY, _("Selecionar todos"))
        select_none_btn = wx.Button(self, wx.ID_ANY, _("Desmarcar todos"))
        select_all_btn.Bind(wx.EVT_BUTTON, lambda _evt: self._set_all_checked(True))
        select_none_btn.Bind(wx.EVT_BUTTON, lambda _evt: self._set_all_checked(False))
        select_row.Add(select_all_btn, 0, wx.RIGHT, 6)
        select_row.Add(select_none_btn, 0)
        root.Add(select_row, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

        button_sizer = wx.StdDialogButtonSizer()
        ok_btn = wx.Button(self, wx.ID_OK)
        cancel_btn = wx.Button(self, wx.ID_CANCEL)
        button_sizer.AddButton(ok_btn)
        button_sizer.AddButton(cancel_btn)
        button_sizer.Realize()
        root.Add(button_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 8)

        self.SetSizerAndFit(root)

    def _set_all_checked(self, checked: bool) -> None:
        for i in range(self.checklist.GetCount()):
            self.checklist.Check(i, checked)

    def selected_records(self) -> list[TrackRecord]:
        return [r for i, r in enumerate(self._records) if self.checklist.IsChecked(i)]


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


_SUPPORT_REPO_URL = "https://github.com/idalgizio-gomes/EMC-EMI_Kicad"
_SUPPORT_AUTHOR = "Idalgízio Gomes"


class AboutDialog(wx.Dialog):
    """"Sobre / Suporte" — credita o autor e liga ao repositorio GitHub
    para questoes/bugs/sugestoes."""

    def __init__(self, parent: wx.Window | None, palette=None, dark: bool = False) -> None:
        super().__init__(
            parent,
            title=_("Sobre / Suporte"),
            size=(420, 260),
            style=wx.DEFAULT_DIALOG_STYLE,
        )

        outer = wx.BoxSizer(wx.VERTICAL)

        title_text = wx.StaticText(self, label="EMC/EMI Analyzer")
        font = title_text.GetFont()
        font.MakeBold()
        font.SetPointSize(font.GetPointSize() + 2)
        title_text.SetFont(font)
        outer.Add(title_text, 0, wx.ALL, 12)

        author_text = wx.StaticText(
            self, label=_("Criado e mantido por {author}.").format(author=_SUPPORT_AUTHOR)
        )
        outer.Add(author_text, 0, wx.LEFT | wx.RIGHT, 12)

        support_text = wx.StaticText(
            self,
            label=_(
                "Para questoes, sugestoes ou reportar problemas, usa o "
                "repositorio no GitHub:"
            ),
        )
        support_text.Wrap(380)
        outer.Add(support_text, 0, wx.ALL, 12)

        link = wx.adv.HyperlinkCtrl(self, wx.ID_ANY, _SUPPORT_REPO_URL, _SUPPORT_REPO_URL)
        outer.Add(link, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        close_btn = wx.Button(self, wx.ID_OK, label=_("Fechar"))
        outer.Add(close_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 12)

        self.SetSizer(outer)

        # Secondary windows don't inherit the main dialog's theme
        # automatically (see the i18n/theming skill notes) - applied
        # explicitly here using whatever palette the caller is currently on.
        if palette is not None:
            apply_theme(self, palette)
            apply_dark_titlebar(self, dark)


class EMCEMIGUI(wx.Dialog):
    def __init__(self, parent: wx.Window | None) -> None:
        wx.Dialog.__init__(
            self,
            parent,
            id=wx.ID_ANY,
            title=_("EMC/EMI Analyzer"),
            pos=wx.DefaultPosition,
            size=wx.Size(720, 560),
            style=wx.DEFAULT_DIALOG_STYLE
            | wx.RESIZE_BORDER
            | wx.BORDER_DEFAULT
            | wx.MAXIMIZE_BOX
            | wx.MINIMIZE_BOX,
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

        bottom_row = wx.BoxSizer(wx.HORIZONTAL)
        about_btn = wx.Button(self, wx.ID_ANY, _("Sobre / Suporte"))
        about_btn.Bind(wx.EVT_BUTTON, self._on_show_about)
        bottom_row.Add(about_btn, 0, wx.ALIGN_CENTER_VERTICAL)
        bottom_row.AddStretchSpacer(1)

        close_sizer = wx.StdDialogButtonSizer()
        close_btn = wx.Button(self, wx.ID_CLOSE)
        close_sizer.AddButton(close_btn)
        close_sizer.Realize()
        bottom_row.Add(close_sizer, 0)
        root.Add(bottom_row, 0, wx.EXPAND | wx.ALL, 8)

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
        import_btn = wx.Button(self, wx.ID_ANY, _("Importar da placa"))
        add_btn.Bind(wx.EVT_BUTTON, self._on_add_row)
        remove_btn.Bind(wx.EVT_BUTTON, self._on_remove_row)
        import_btn.Bind(wx.EVT_BUTTON, self._on_import_from_board)
        row.Add(add_btn, 0, wx.RIGHT, 6)
        row.Add(remove_btn, 0, wx.RIGHT, 6)
        row.Add(import_btn, 0)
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

    def _on_show_about(self, _event: wx.CommandEvent) -> None:
        palette = self.theme_manager.current_palette()
        dark = self.theme_manager.is_dark_effective()
        dlg = AboutDialog(self, palette=palette, dark=dark)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_add_row(self, _event: wx.CommandEvent) -> None:
        self.input_grid.AppendRows(1)

    def _on_remove_row(self, _event: wx.CommandEvent) -> None:
        rows = self.input_grid.GetNumberRows()
        if rows > 2:
            self.input_grid.DeleteRows(rows - 1, 1)

    def _on_import_from_board(self, _event: wx.CommandEvent) -> None:
        """Handler do botao "Importar da placa": le trilhas reais da placa
        aberta no KiCad (board_extraction.py), deixa o utilizador escolher
        quais num picker, e acrescenta-as (nunca substitui) as linhas
        existentes na grelha. Lida de forma honesta com o caso de correr
        fora do KiCad / sem placa aberta / sem trilhas de cobre - nunca
        finge sucesso (mesmo principio ja seguido em _solver_error_message)."""
        try:
            board = board_extraction.get_current_board()
            records = board_extraction.list_tracks(board)
        except board_extraction.BoardExtractionError as exc:
            wx.MessageBox(str(exc), _("Importar da placa"), wx.OK | wx.ICON_WARNING)
            return

        if not records:
            wx.MessageBox(
                _("Nao existem trilhas de cobre nesta placa."),
                _("Importar da placa"),
                wx.OK | wx.ICON_INFORMATION,
            )
            return

        picker = TrackPickerDialog(self, records)
        try:
            if picker.ShowModal() != wx.ID_OK:
                return
            chosen = picker.selected_records()
        finally:
            picker.Destroy()

        try:
            rows = board_extraction.records_to_rows(chosen)
        except board_extraction.NoTracksSelectedError as exc:
            wx.MessageBox(str(exc), _("Importar da placa"), wx.OK | wx.ICON_WARNING)
            return

        self._append_imported_rows(rows)

    def _append_imported_rows(self, rows: list[ImportedConductorRow]) -> None:
        """Acrescenta linhas importadas as existentes na grelha (nunca as
        substitui - as linhas manuais continuam editaveis/apagaveis como
        antes, ver docstring do ficheiro)."""
        grid = self.input_grid
        start_row = grid.GetNumberRows()
        grid.AppendRows(len(rows))
        for offset, row in enumerate(rows):
            r = start_row + offset
            grid.SetCellValue(r, COL_NAME, row.name)
            grid.SetCellValue(r, COL_WIDTH, f"{row.width_mm:.4f}")
            grid.SetCellValue(r, COL_LENGTH, f"{row.length_mm:.4f}")
            grid.SetCellValue(r, COL_HEIGHT, f"{row.height_mm:.4f}")
            grid.SetCellValue(r, COL_Y, f"{row.y_mm:.4f}")
        grid.AutoSizeColumns()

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
