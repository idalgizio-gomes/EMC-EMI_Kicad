"""
Seletor de tema explicito — Claro / Escuro / Sistema, mesma convencao do
LibForge (ver skill kicad-plugin-dev / references/i18n-and-theming.md).
Paletas informadas por pointhi/kicad-color-schemes para ficarem coerentes
com o proprio KiCad.

apply_theme() tem de correr DEPOIS do __init__ do dialogo (ver emc_gui.py)
para sobrepor as cores wx.SystemSettings hardcoded no layout — aplicar
antes seria imediatamente sobreposto pelo proprio __init__.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

try:
    import wx

    _HAS_WX = True
except ImportError:
    _HAS_WX = False


class ThemeMode(Enum):
    LIGHT = "light"
    DARK = "dark"
    SYSTEM = "system"


@dataclass
class Palette:
    bg: tuple[int, int, int]
    fg: tuple[int, int, int]
    bg_alt: tuple[int, int, int]  # list/table rows, input fields
    border: tuple[int, int, int]
    accent: tuple[int, int, int]
    disabled_fg: tuple[int, int, int]


# Coerente com o esquema "KiCad Classic" claro/escuro (kicad-color-schemes).
LIGHT_PALETTE = Palette(
    bg=(255, 255, 255),
    fg=(0, 0, 0),
    bg_alt=(245, 245, 245),
    border=(180, 180, 180),
    accent=(0, 120, 215),
    disabled_fg=(120, 120, 120),
)

DARK_PALETTE = Palette(
    bg=(30, 30, 30),
    fg=(230, 230, 230),
    bg_alt=(45, 45, 45),
    border=(80, 80, 80),
    accent=(86, 156, 214),
    disabled_fg=(140, 140, 140),
)


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def detect_system_theme() -> ThemeMode:
    """Heuristica cross-platform: luminancia de wx.SYS_COLOUR_WINDOW.
    Sem wx disponivel (fora do KiCad), assume-se claro por omissao."""
    if not _HAS_WX:
        return ThemeMode.LIGHT

    colour = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
    rgb = (colour.Red(), colour.Green(), colour.Blue())
    return ThemeMode.DARK if _luminance(rgb) < 128 else ThemeMode.LIGHT


def resolve_palette(mode: ThemeMode) -> Palette:
    if mode == ThemeMode.DARK:
        return DARK_PALETTE
    if mode == ThemeMode.LIGHT:
        return LIGHT_PALETTE
    # SYSTEM
    return DARK_PALETTE if detect_system_theme() == ThemeMode.DARK else LIGHT_PALETTE


if _HAS_WX:

    def apply_theme(window: "wx.Window", palette: Palette) -> None:
        """Aplica a paleta recursivamente a `window` e a todos os widgets
        filhos. Chamar DEPOIS do __init__ do dialogo correr."""
        bg = wx.Colour(*palette.bg)
        fg = wx.Colour(*palette.fg)
        bg_alt = wx.Colour(*palette.bg_alt)

        window.SetBackgroundColour(bg)
        window.SetForegroundColour(fg)

        for child in window.GetChildren():
            if isinstance(child, (wx.ListCtrl, wx.TextCtrl)):
                child.SetBackgroundColour(bg_alt)
                child.SetForegroundColour(fg)
            else:
                child.SetBackgroundColour(bg)
                child.SetForegroundColour(fg)
            apply_theme(child, palette)

        window.Refresh()
        window.Layout()

    def apply_dark_titlebar(window: "wx.Window", dark: bool) -> None:
        """Windows 10/11: escurece tambem a barra de titulo nativa via DWM.
        Falha silenciosa (nao critica) noutras plataformas."""
        import sys

        if sys.platform != "win32":
            return
        try:
            import ctypes

            DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            hwnd = window.GetHandle()
            value = ctypes.c_int(1 if dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd,
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
        except Exception:
            pass

else:

    def apply_theme(window, palette) -> None:  # type: ignore[no-redef]
        raise RuntimeError(
            "wx is not available in this environment — apply_theme() only works "
            "inside KiCad's embedded Python (or a wxPython dev install)."
        )

    def apply_dark_titlebar(window, dark) -> None:  # type: ignore[no-redef]
        raise RuntimeError(
            "wx is not available in this environment — apply_dark_titlebar() only "
            "works inside KiCad's embedded Python (or a wxPython dev install)."
        )


class ThemeManager:
    """Estado de tema persistido via config.ini (secção [UI], chave
    'theme'). set_mode() aplica a paleta ao vivo — a troca de tema funciona
    100% sem reiniciar, ao contrario da troca de idioma para labels ja
    construidos."""

    def __init__(self, window: "wx.Window | None" = None, initial_mode: ThemeMode = ThemeMode.SYSTEM) -> None:
        self.window = window
        self.mode = initial_mode

    def set_mode(self, mode: ThemeMode) -> Palette:
        self.mode = mode
        palette = resolve_palette(mode)
        if self.window is not None:
            apply_theme(self.window, palette)
            apply_dark_titlebar(self.window, self.is_dark_effective())
        return palette

    def current_palette(self) -> Palette:
        return resolve_palette(self.mode)

    def is_dark_effective(self) -> bool:
        """Resolves SYSTEM to the actual OS theme — unlike comparing
        `self.mode == ThemeMode.DARK` directly, which is always False while
        the user has "Sistema" selected even if the OS is in dark mode."""
        return self.mode == ThemeMode.DARK or (
            self.mode == ThemeMode.SYSTEM and detect_system_theme() == ThemeMode.DARK
        )
