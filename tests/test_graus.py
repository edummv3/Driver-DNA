"""Jogo em português: '12 graus' e '-4.0 graus' são graus (Temerario, 22/12/2026)."""

import json

from driverdna.setup.params import parse_value, read_setup
from driverdna.setup.table import SetupTable


def test_graus_e_grau_sao_deg():
    for raw in ("-4.0 graus", "12 graus", "1 grau", "-3.2 deg", "-3.2°"):
        v = parse_value(raw)
        assert v.unit == "deg", raw
    assert parse_value("12 graus").base() == (12.0, "deg")


def test_tabela_antiga_com_graus_continua_a_valer(tmp_path):
    car = "Lamborghini Temerario GT3"
    t0 = SetupTable(tmp_path, car)
    pasta = t0.path.parent
    pasta.mkdir(parents=True)
    antiga = {"camber_lf": {"unit": "graus", "values": [-4.1, -4.0, -3.7], "clicks": [], "texts": [], "dec": 1},
              "camber_lf@deg": {"unit": "deg", "values": [-3.5], "clicks": [], "texts": []},
              "arb_r": {"unit": "", "values": [3, 4, 5], "clicks": [], "texts": []},
              "spring_lf": {"unit": "cliques", "values": [1], "clicks": [], "texts": []},
              "spring_lf@clicks": {"unit": "clicks", "values": [2], "clicks": [], "texts": []}}
    t0.path.write_text(json.dumps(antiga), encoding="utf-8")
    antes = t0.path.read_bytes()
    t = SetupTable(tmp_path, car)
    assert t.path.read_bytes() == antes  # ler não reescreve o ficheiro
    assert t.data["camber_lf"]["unit"] == "deg" and t.data["camber_lf"]["values"] == [-4.1, -4.0, -3.7, -3.5]
    assert "camber_lf@deg" not in t.data and "camber_lf@graus" not in t.data
    assert t.data["spring_lf"]["unit"] == "clicks" and sorted(t.data["spring_lf"]["values"]) == [1, 2]
    assert t.data["arb_r"]["values"] == [3, 4, 5]
    # um valor novo lido do jogo em português cai na mesma tabela, não numa à parte
    t.registar(read_setup({"Chassis": {"LeftFront": {"Camber": "-3.9 graus"}}}))
    assert "camber_lf@deg" not in t.data and -3.9 in t.data["camber_lf"]["values"]
