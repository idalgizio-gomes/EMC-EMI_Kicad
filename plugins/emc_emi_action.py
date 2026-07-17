"""
Ponto de entrada do EMC/EMI Analyzer — usado tanto pelo registo classico
pcbnew.ActionPlugin (plugins/__init__.py) como pelo manifesto da IPC API
(plugins/plugin.json, "entrypoint": "emc_emi_action.py"), a correr como
script standalone quando invocado pelo KiCad >=9 via IPC API.
"""

from __future__ import annotations

import sys
from pathlib import Path

script_dir = Path(__file__).resolve().parent
if str(script_dir) not in sys.path:
    sys.path.insert(0, str(script_dir))

try:
    import wx
except ImportError:
    print("Error: wx not available - plugin cannot run without wxPython")
    sys.exit(1)

try:
    from .emc_gui import show_emc_gui
    from .i18n import setup_i18n
except ImportError:
    from emc_gui import show_emc_gui  # type: ignore[import-not-found,no-redef]
    from i18n import setup_i18n  # type: ignore[import-not-found,no-redef]


def run_analysis(parent: "wx.Window | None" = None) -> None:
    """Configura i18n (deteta lingua do sistema, cai para pt por omissao) e
    abre o dialogo principal. Chamada tanto pelo registo classico
    pcbnew.ActionPlugin.Run() como pelo bloco __main__ abaixo (entrypoint
    IPC API standalone)."""
    setup_i18n()

    app = None
    if wx.GetApp() is None:
        app = wx.App()

    show_emc_gui(parent)

    if app is not None:
        app.Destroy()


if __name__ == "__main__":
    run_analysis()
