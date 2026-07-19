from __future__ import annotations

import math
from pathlib import Path

import pytest
from solvers.fasthenry_wrapper import (
    Conductor,
    generate_inp,
    parse_zc_matrix,
    run_fasthenry,
)
from solvers.process_runner import ProcessResult

# Fixture escrita a mao no formato Zc.mat assumido/documentado no topo de
# fasthenry_wrapper.py (cabecalho "Impedance matrix for frequency = ... Hz"
# seguido de N linhas com 2*N valores reais intercalados re/im) — NAO
# depende do binario FastHenry2 real estar instalado.
ZC_FIXTURE_1F = """\
Impedance matrix for frequency = 1.000000e+06 Hz
1.234560e-02  3.141593e-05  2.345678e-04  1.234567e-06
2.345678e-04  1.234567e-06  1.456789e-02  3.567891e-05
"""

ZC_FIXTURE_2F = """\
Impedance matrix for frequency = 1.000000e+06 Hz
1.234560e-02  3.141593e-05  2.345678e-04  1.234567e-06
2.345678e-04  1.234567e-06  1.456789e-02  3.567891e-05

Impedance matrix for frequency = 1.000000e+07 Hz
2.000000e-02  6.283186e-05  4.000000e-04  2.000000e-06
4.000000e-04  2.000000e-06  2.500000e-02  7.000000e-05
"""


def _two_conductors() -> list[Conductor]:
    return [
        Conductor(name="T1", start_mm=(0, 0, 0.5), end_mm=(20, 0, 0.5), width_mm=0.2, height_mm=0.035),
        Conductor(name="T2", start_mm=(0, 0.5, 0.5), end_mm=(20, 0.5, 0.5), width_mm=0.2, height_mm=0.035),
    ]


# -- generate_inp() -----------------------------------------------------------


def test_generate_inp_has_required_sections() -> None:
    text = generate_inp(_two_conductors(), frequency_hz=1e6)
    assert ".units MM" in text
    assert ".default sigma=" in text
    assert ".freq fmin=1e+06 fmax=1e+06" in text
    assert text.strip().endswith(".end")


def test_generate_inp_defines_a_node_pair_and_element_per_conductor() -> None:
    text = generate_inp(_two_conductors(), frequency_hz=1e6)
    assert "N1a x=0 y=0 z=0.5" in text
    assert "N1b x=20 y=0 z=0.5" in text
    assert "N2a x=0 y=0.5 z=0.5" in text
    assert "N2b x=20 y=0.5 z=0.5" in text
    assert "E1 N1a N1b w=0.2 h=0.035" in text
    assert "E2 N2a N2b w=0.2 h=0.035" in text


def test_generate_inp_declares_one_external_port_per_conductor() -> None:
    text = generate_inp(_two_conductors(), frequency_hz=1e6)
    assert ".external N1a N1b" in text
    assert ".external N2a N2b" in text


def test_generate_inp_requires_at_least_one_conductor() -> None:
    with pytest.raises(ValueError):
        generate_inp([], frequency_hz=1e6)


# -- parse_zc_matrix() ---------------------------------------------------------


def test_parse_zc_matrix_single_frequency() -> None:
    blocks = parse_zc_matrix(ZC_FIXTURE_1F, conductor_count=2)
    assert len(blocks) == 1
    block = blocks[0]
    assert block.frequency_hz == pytest.approx(1e6)
    assert block.z_matrix[0][0] == complex(1.234560e-02, 3.141593e-05)
    assert block.z_matrix[0][1] == complex(2.345678e-04, 1.234567e-06)
    assert block.z_matrix[1][0] == complex(2.345678e-04, 1.234567e-06)
    assert block.z_matrix[1][1] == complex(1.456789e-02, 3.567891e-05)


def test_parse_zc_matrix_multiple_frequencies() -> None:
    blocks = parse_zc_matrix(ZC_FIXTURE_2F, conductor_count=2)
    assert [b.frequency_hz for b in blocks] == [pytest.approx(1e6), pytest.approx(1e7)]


def test_parse_zc_matrix_raises_on_empty_input() -> None:
    with pytest.raises(ValueError):
        parse_zc_matrix("", conductor_count=2)


def test_parse_zc_matrix_raises_on_row_count_mismatch() -> None:
    truncated = "Impedance matrix for frequency = 1.000000e+06 Hz\n1.0 2.0 3.0 4.0\n"
    with pytest.raises(ValueError):
        parse_zc_matrix(truncated, conductor_count=2)


# Fixture no formato REAL publicado do FastHenry2 (nao o assumido): SEM
# sufixo "Hz" no cabecalho, com uma linha "N x N" a seguir, e valores em
# notacao complexa "<re> +<im>j" em vez de dois numeros planos. Verificado
# contra um exemplo real de 2 condutores a 0.1592 Hz publicado online.
ZC_FIXTURE_REAL_FORMAT = (
    "Impedance matrix for frequency = 0.1592\n"
    "2 x 2\n"
    "0.408091 +0.00182523j    1.03128e-19 +0.00069845j\n"
    "-1.67805e-19 +0.000698737j   0.255256 +0.00088569j\n"
)


def test_parse_zc_matrix_handles_real_fasthenry2_format_without_hz_suffix() -> None:
    blocks = parse_zc_matrix(ZC_FIXTURE_REAL_FORMAT, conductor_count=2)
    assert len(blocks) == 1
    block = blocks[0]
    assert block.frequency_hz == pytest.approx(0.1592)
    assert block.z_matrix[0][0] == pytest.approx(complex(0.408091, 0.00182523))
    assert block.z_matrix[0][1] == pytest.approx(complex(1.03128e-19, 0.00069845))
    assert block.z_matrix[1][1] == pytest.approx(complex(0.255256, 0.00088569))


# -- CouplingResult derived quantities -----------------------------------------


def test_coupling_result_self_and_mutual_inductance() -> None:
    blocks = parse_zc_matrix(ZC_FIXTURE_1F, conductor_count=2)
    from solvers.fasthenry_wrapper import CouplingResult

    result = CouplingResult(conductor_names=["T1", "T2"], frequencies=blocks)

    omega = 2 * math.pi * 1e6
    l_self = result.self_inductance_h(1e6)
    assert l_self[0] == pytest.approx(3.141593e-05 / omega)
    assert l_self[1] == pytest.approx(3.567891e-05 / omega)

    mutual = result.mutual_inductance_h(1e6)
    assert mutual[0][1] == pytest.approx(1.234567e-06 / omega)

    k = result.coupling_coefficient(1e6, 0, 1)
    expected_k = (1.234567e-06 / omega) / math.sqrt(
        (3.141593e-05 / omega) * (3.567891e-05 / omega)
    )
    assert k == pytest.approx(expected_k)


def test_coupling_result_unknown_frequency_raises() -> None:
    from solvers.fasthenry_wrapper import CouplingResult

    result = CouplingResult(conductor_names=["T1", "T2"], frequencies=[])
    with pytest.raises(ValueError):
        result.self_inductance_h(1e6)


# -- run_fasthenry() orchestration, mocked subprocess (no real binary) --------


def test_run_fasthenry_writes_inp_and_parses_output_without_real_binary(tmp_path, monkeypatch) -> None:
    def _fake_run_solver(candidates, args, *, cwd, timeout, configured_path=None, bundled_dir=None):
        # simula o FastHenry2 real: consome o .inp (ja escrito por
        # run_fasthenry antes desta chamada) e produz Zc.mat em cwd.
        inp_path = Path(args[0])
        assert inp_path.is_file()
        (Path(cwd) / "Zc.mat").write_text(ZC_FIXTURE_1F, encoding="utf-8")
        return ProcessResult(executable="fake-fasthenry2", returncode=0, stdout="", stderr="")

    monkeypatch.setattr("solvers.fasthenry_wrapper.run_solver", _fake_run_solver)

    result = run_fasthenry(_two_conductors(), frequency_hz=1e6, work_dir=tmp_path)

    assert result.conductor_names == ["T1", "T2"]
    assert result.self_inductance_h(1e6)[0] == pytest.approx(3.141593e-05 / (2 * math.pi * 1e6))


def test_run_fasthenry_raises_if_solver_never_produced_zc_mat(tmp_path, monkeypatch) -> None:
    def _fake_run_solver(candidates, args, *, cwd, timeout, configured_path=None, bundled_dir=None):
        return ProcessResult(executable="fake-fasthenry2", returncode=0, stdout="", stderr="")

    monkeypatch.setattr("solvers.fasthenry_wrapper.run_solver", _fake_run_solver)

    with pytest.raises(FileNotFoundError):
        run_fasthenry(_two_conductors(), frequency_hz=1e6, work_dir=tmp_path)
