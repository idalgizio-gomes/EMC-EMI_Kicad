from __future__ import annotations

from pathlib import Path

import pytest
from solvers.fastcap_wrapper import (
    PlateConductor,
    generate_list_file,
    generate_panel_file,
    parse_capacitance_matrix,
    run_fastcap,
)
from solvers.process_runner import ProcessResult

# Fixture escrita a mao no formato assumido/documentado no topo de
# fastcap_wrapper.py (bloco "CAPACITANCE MATRIX" no stdout do FastCap2,
# valores em picofarad) — NAO depende do binario FastCap2/FasterCap real
# estar instalado.
FASTCAP_STDOUT_FIXTURE = """\
Some unrelated FastCap2 banner / progress output
Iteration 1 ...
CAPACITANCE MATRIX, pF
                    T1              T2
T1              1.234e-01      -5.678e-02
T2             -5.678e-02       2.345e-01

Total time: 0.42 seconds
"""


def _two_plates() -> list[PlateConductor]:
    return [
        PlateConductor(name="T1", x_mm=10, y_mm=0, z_mm=0.5, length_mm=20, width_mm=0.2),
        PlateConductor(name="T2", x_mm=10, y_mm=0.5, z_mm=0.5, length_mm=20, width_mm=0.2),
    ]


# -- geometry: corners / panel / list file generation --------------------------


def test_plate_conductor_corners_are_centered_rectangle() -> None:
    plate = PlateConductor(name="T1", x_mm=10, y_mm=0, z_mm=0.5, length_mm=20, width_mm=0.2)
    corners = plate.corners_mm()
    assert len(corners) == 4
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    zs = [c[2] for c in corners]
    assert min(xs) == pytest.approx(0.0)
    assert max(xs) == pytest.approx(20.0)
    assert min(ys) == pytest.approx(-0.1)
    assert max(ys) == pytest.approx(0.1)
    assert all(z == pytest.approx(0.5) for z in zs)


def test_generate_panel_file_has_quickif_quad_line() -> None:
    plate = PlateConductor(name="T1", x_mm=10, y_mm=0, z_mm=0.5, length_mm=20, width_mm=0.2)
    text = generate_panel_file(plate)
    assert text.startswith("0 ")
    assert "T1" in text
    lines = [line for line in text.splitlines() if line.startswith("Q ")]
    assert len(lines) == 1
    # "Q <id> x1 y1 z1 x2 y2 z2 x3 y3 z3 x4 y4 z4" -> 2 + 12 tokens
    assert len(lines[0].split()) == 14


def test_generate_list_file_references_one_qui_per_conductor() -> None:
    # Sintaxe real do .lst (verificada em src/input.c, read_list_file(), e
    # contra o binario de consola real): linha de condutor `C`, nao `Q`
    # (esse prefixo so e valido dentro do proprio .qui).
    text = generate_list_file(_two_plates())
    assert "C cond_0.qui" in text
    assert "C cond_1.qui" in text


# -- parse_capacitance_matrix() -------------------------------------------------


def test_parse_capacitance_matrix_extracts_diagonal_and_mutual() -> None:
    result = parse_capacitance_matrix(FASTCAP_STDOUT_FIXTURE, conductor_names=["T1", "T2"])
    assert result.conductor_names == ["T1", "T2"]
    # pF -> F
    assert result.c_matrix_f[0][0] == pytest.approx(1.234e-01 * 1e-12)
    assert result.c_matrix_f[1][1] == pytest.approx(2.345e-01 * 1e-12)
    assert result.mutual_capacitance_f(0, 1) == pytest.approx(-5.678e-02 * 1e-12)
    assert result.mutual_capacitance_f(1, 0) == pytest.approx(-5.678e-02 * 1e-12)


def test_parse_capacitance_matrix_raises_without_header() -> None:
    with pytest.raises(ValueError):
        parse_capacitance_matrix("no matrix here at all", conductor_names=["T1", "T2"])


def test_parse_capacitance_matrix_raises_on_row_count_mismatch() -> None:
    truncated = "CAPACITANCE MATRIX, pF\n     T1\nT1   1.0\n"
    with pytest.raises(ValueError):
        parse_capacitance_matrix(truncated, conductor_names=["T1", "T2"])


# A unidade declarada no cabeçalho varia por versão/flags do FastCap2 (um
# exemplo real publicado usa "nanofarads" por extenso, não "pF"). O parser
# tem de LER essa unidade em vez de assumir sempre picofarad.
FASTCAP_STDOUT_FIXTURE_NANOFARADS = """\
CAPACITANCE MATRIX, nanofarads
                    T1              T2
T1              1.565e+00      -1.203e+00
T2             -1.203e+00       1.565e+00
"""


def test_parse_capacitance_matrix_reads_unit_from_header_nanofarads() -> None:
    result = parse_capacitance_matrix(
        FASTCAP_STDOUT_FIXTURE_NANOFARADS, conductor_names=["T1", "T2"]
    )
    # nF -> F (1e-9), NAO 1e-12 (pF) - prova que a unidade foi lida do
    # cabecalho, nao assumida por omissao.
    assert result.c_matrix_f[0][0] == pytest.approx(1.565e+00 * 1e-9)
    assert result.mutual_capacitance_f(0, 1) == pytest.approx(-1.203e+00 * 1e-9)


# -- run_fastcap() orchestration, mocked subprocess (no real binary) -----------


def test_run_fastcap_writes_geometry_and_parses_stdout_without_real_binary(tmp_path, monkeypatch) -> None:
    def _fake_run_solver(candidates, args, *, cwd, timeout, configured_path=None, bundled_dir=None):
        # args[0] e "-l<caminho>" (flag colada ao caminho, sem espaco) -
        # ver nota em run_fastcap() sobre a sintaxe real do binario.
        assert args[0].startswith("-l")
        list_path = Path(args[0][len("-l"):])
        assert list_path.is_file()
        assert (Path(cwd) / "cond_0.qui").is_file()
        assert (Path(cwd) / "cond_1.qui").is_file()
        return ProcessResult(
            executable="fake-fastcap2", returncode=0, stdout=FASTCAP_STDOUT_FIXTURE, stderr=""
        )

    monkeypatch.setattr("solvers.fastcap_wrapper.run_solver", _fake_run_solver)

    result = run_fastcap(_two_plates(), work_dir=tmp_path)

    assert result.conductor_names == ["T1", "T2"]
    assert result.c_matrix_f[0][0] == pytest.approx(1.234e-01 * 1e-12)


def test_run_fastcap_requires_at_least_one_conductor(tmp_path) -> None:
    with pytest.raises(ValueError):
        run_fastcap([], work_dir=tmp_path)
