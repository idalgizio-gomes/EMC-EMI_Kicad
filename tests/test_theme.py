from __future__ import annotations

import theme as theme_module
from theme import DARK_PALETTE, LIGHT_PALETTE, ThemeManager, ThemeMode, _luminance, resolve_palette


def test_resolve_palette_light() -> None:
    assert resolve_palette(ThemeMode.LIGHT) is LIGHT_PALETTE


def test_resolve_palette_dark() -> None:
    assert resolve_palette(ThemeMode.DARK) is DARK_PALETTE


def test_resolve_palette_system_without_wx_defaults_light() -> None:
    """Neste venv de dev o wx nao esta instalado, por isso
    detect_system_theme() tem de ter um fallback seguro em vez de rebentar."""
    if theme_module._HAS_WX:
        return  # nada de significativo a verificar se wx ESTIVER instalado aqui
    palette = resolve_palette(ThemeMode.SYSTEM)
    assert palette is LIGHT_PALETTE


def test_luminance_white_is_bright() -> None:
    assert _luminance((255, 255, 255)) > 200


def test_luminance_black_is_dark() -> None:
    assert _luminance((0, 0, 0)) < 50


def test_light_and_dark_palettes_are_distinct() -> None:
    assert LIGHT_PALETTE.bg != DARK_PALETTE.bg
    assert LIGHT_PALETTE.fg != DARK_PALETTE.fg


def test_theme_manager_without_window_does_not_crash() -> None:
    manager = ThemeManager(window=None, initial_mode=ThemeMode.LIGHT)
    palette = manager.set_mode(ThemeMode.DARK)
    assert palette is DARK_PALETTE
    assert manager.mode == ThemeMode.DARK


def test_theme_manager_current_palette_reflects_mode() -> None:
    manager = ThemeManager(initial_mode=ThemeMode.DARK)
    assert manager.current_palette() is DARK_PALETTE


def test_theme_manager_is_dark_effective_for_system_mode() -> None:
    """SYSTEM nao pode ser confundido com "nunca escuro" so por comparacao
    direta a ThemeMode.DARK — is_dark_effective() tem de resolver SYSTEM
    para o tema real do OS."""
    manager = ThemeManager(initial_mode=ThemeMode.SYSTEM)
    expected = theme_module.detect_system_theme() == ThemeMode.DARK
    assert manager.is_dark_effective() == expected


def test_apply_theme_raises_clearly_without_wx() -> None:
    if theme_module._HAS_WX:
        return
    try:
        theme_module.apply_theme(None, LIGHT_PALETTE)
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        assert "wx is not available" in str(e)
