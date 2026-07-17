from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_gitignore_does_not_exclude_shipped_translations() -> None:
    """Guarda de regressao: o template generico de .gitignore Python exclui
    *.mo como artefacto de build, mas o i18n deste plugin le
    plugins/locale/*.mo diretamente em runtime (nao ha passo de build no
    caminho de instalacao do KiCad) — se essa exclusao for alguma vez
    restaurada sem a negacao abaixo, o pt.mo compilado deixa silenciosamente
    de ser commitado e a traducao desaparece num clone novo."""
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "!plugins/locale/**/*.mo" in gitignore


def test_pt_translation_actually_shipped_on_disk() -> None:
    """Nao basta a configuracao do gitignore - o catalogo compilado tem de
    existir mesmo, senao o plugin regressa silenciosamente a mostrar so o
    texto-fonte (portugues) sem erro nenhum a assinalar isso."""
    mo_path = REPO_ROOT / "plugins" / "locale" / "pt" / "LC_MESSAGES" / "emcemi.mo"
    assert mo_path.is_file(), "Run tools/i18n_compile.py before shipping"


def test_metadata_json_identifier_is_distinct_from_sibling_plugins() -> None:
    """Regressao para o bug documentado na skill kicad-plugin-dev: os 3
    pontos de identidade tem de ser unicos face a qualquer outro plugin ja
    instalado, senao o KiCad esconde um deles silenciosamente."""
    import json

    metadata = json.loads((REPO_ROOT / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["identifier"] == "com.github.idalgizio-gomes.kicad-emc-emi"
    assert metadata["identifier"] not in (
        "com.github.idalgizio-gomes.kicad-libforge",
        "com.github.idalgizio-gomes.kicad-chat-assistant",
    )


def test_plugin_json_identifier_matches_metadata() -> None:
    import json

    metadata = json.loads((REPO_ROOT / "metadata.json").read_text(encoding="utf-8"))
    plugin_manifest = json.loads((REPO_ROOT / "plugins" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin_manifest["identifier"] == metadata["identifier"]
