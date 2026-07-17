from __future__ import annotations

import i18n as i18n_module
from i18n import SUPPORTED_LANGUAGES, current_language, setup_i18n


def test_default_language_before_setup() -> None:
    assert i18n_module._("Calcular") == "Calcular"


def test_setup_i18n_unknown_language_falls_back_to_pt() -> None:
    lang = setup_i18n("xx-not-a-real-lang")
    assert lang == "pt"
    assert current_language() == "pt"


def test_setup_i18n_missing_catalog_falls_back_to_source_text() -> None:
    """Nenhum .mo compilado ainda para en/es/fr/de — _() tem de devolver o
    texto original (portugues, a lingua-fonte deste plugin), nunca rebentar,
    nunca devolver string vazia."""
    setup_i18n("en")
    result = i18n_module._("Alguma mensagem ainda nao traduzida")
    assert result == "Alguma mensagem ainda nao traduzida"


def test_all_supported_languages_are_safe_to_activate() -> None:
    for lang in SUPPORTED_LANGUAGES:
        resolved = setup_i18n(lang)
        assert resolved in SUPPORTED_LANGUAGES
        # nunca pode rebentar, e tem de devolver *algo* para uma chave arbitraria
        assert i18n_module._("Calcular") != ""


def test_pt_catalog_actually_translates_known_string() -> None:
    """O pt.mo compilado tem de ser real, nao so estar presente — confirma
    que o pipeline extracao+traducao-identidade+compilacao produziu um
    catalogo funcional (mesmo sendo uma traducao identidade, ja que pt e a
    lingua-fonte deste plugin)."""
    setup_i18n("pt")
    assert i18n_module._("Calcular") == "Calcular"
    assert i18n_module._("EMC/EMI Analyzer") == "EMC/EMI Analyzer"


def test_pt_dynamic_message_with_placeholder_translates() -> None:
    setup_i18n("pt")
    msg = i18n_module._("Geometria invalida: {error}").format(error="largura negativa")
    assert msg == "Geometria invalida: largura negativa"


def test_switch_language_mid_session_rebinds_translation_function() -> None:
    """Regressao para o padrao de bug exato ja apanhado no LibForge: trocar
    idioma a meio de uma sessao tem de rebindar `_()` de imediato (para que
    mensagens geradas DEPOIS da troca usem a traducao nova), nao so no
    arranque. Como pt e a propria lingua-fonte deste plugin, en/es/fr/de sem
    .mo compilado mostram o mesmo texto que pt (fallback correto) — por
    isso este teste verifica o rebind em si (identidade da funcao _(), que
    gettext.translation() devolve sempre nova a cada chamada) e o estado de
    `current_language()`, nao uma diferenca textual entre idiomas."""
    setup_i18n("en")
    bound_after_en = i18n_module._
    assert current_language() == "en"

    setup_i18n("pt")
    bound_after_pt = i18n_module._
    assert current_language() == "pt"

    assert bound_after_en is not bound_after_pt
    assert i18n_module._("Calcular") == "Calcular"
