"""Mudanças só com prova: telemetria ou setups de referência. Funciona para qualquer carro e pista."""

from types import SimpleNamespace

from driverdna.setup import biblioteca
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable

CAR = "Chevrolet Corvette Z06 GT3.R"
TRACK = "Autodromo Nazionale Monza"


def _setup(wing="7.5°", arb_r="0", pressao="165 kPa"):
    return read_setup({
        "TiresAero": {c: {"StartingPressure": pressao} for c in ("LeftFront", "RightFront", "LeftRear", "RightRear")},
        "Chassis": {"Front": {"ArbBlades": "6"}, "Rear": {"ArbBlades": arb_r, "WingAngle": wing}}})


def _stint(params, diag=None):
    laps = [SimpleNamespace(lap_time=t, meta={"valid": True}) for t in (109.0, 109.1, 109.2, 109.1)]
    return SimpleNamespace(params=params, laps=laps, cond={"track_c": 30, "wet": False}, diag=diag)


def test_guarda_so_setups_sem_mexer(tmp_path):
    p = _setup()
    assert biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "iracing_sprint.sto", "modificado": 0}, p)
    assert biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "x.sto", "modificado": 1}, p) is None  # mexido: não é exemplo
    assert biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "", "modificado": 0}, p) is None
    ex = biblioteca.carrega(tmp_path, "c", TRACK)
    assert len(ex) == 1 and ex[0]["origem"] == "iRacing (oficial)"
    assert biblioteca.carrega(tmp_path, "c", "Spa") == []


def test_compara_com_os_exemplos(tmp_path):
    for i, w in enumerate(("6.5°", "7.5°")):
        biblioteca.guarda(tmp_path, "c", TRACK, {"nome": f"GO {i}.sto", "modificado": 0}, _setup(wing=w))
    c = biblioteca.compara(_setup(wing="9.5°"), biblioteca.carrega(tmp_path, "c", TRACK))
    assert c["wing"]["min"] == 6.5 and c["wing"]["max"] == 7.5 and c["wing"]["fora"] == "acima"
    assert "6,5 a 7,5" in biblioteca.texto_intervalo(c["wing"])


def test_folha_mostra_exemplos_e_diz_o_que_nao_sabe(tmp_path):
    table = SetupTable(tmp_path, CAR)
    f = gerar(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(), table, [])
    assert any("setups de referência" in x for x in f["nao_sei"])
    biblioteca.guarda(tmp_path, table.spec["id"], TRACK, {"nome": "GO R.sto", "modificado": 0}, _setup(pressao="159 kPa"))
    f = gerar(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(), table, [])
    asa = next(it for it in f["folha"] if it["nome"] == "Asa traseira")
    assert "setups de referência desta pista" in asa["porque"]
    assert f["exemplos"] and not any("setups de referência" in x for x in f["nao_sei"])


def test_pressao_fica_se_os_exemplos_nao_usam_o_minimo(tmp_path):
    table = SetupTable(tmp_path, CAR)
    biblioteca.guarda(tmp_path, table.spec["id"], TRACK, {"nome": "GO R.sto", "modificado": 0}, _setup(pressao="165 kPa"))
    f = gerar(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(pressao="165 kPa"), table, [])
    pr = next(it for it in f["folha"] if it["nome"] == "Pressão a frio (as 4)")
    assert not pr["muda"]


def test_barra_traseira_so_muda_com_prova(tmp_path):
    table = SetupTable(tmp_path, CAR)
    melhor = _setup(wing="9.5°", arb_r="0")
    table.registar(melhor)
    sym = SimpleNamespace(kind="OS", driver_share=0.1, label="Sobreviragem no meio das curvas rápidas", corners=[3])
    diag = SimpleNamespace(fugas=[], symptoms=[sym], onde=lambda cs: "Ascari", corners=[], speed={})
    f = gerar(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(wing="5.5°"), table, [_stint(melhor, diag)])
    barra = next(it for it in f["folha"] if it["nome"] == "Barra estabilizadora (trás)")
    assert barra["proposto"] == "1" and "Ascari" in barra["porque"]


def test_carro_sem_manual_diz_o_que_nao_sabe(tmp_path):
    table = SetupTable(tmp_path, "Carro Novo GT3")
    f = gerar("Carro Novo GT3", "Pista Nova", {}, _setup(), table, [])
    assert any("manual" in x for x in f["nao_sei"]) and any("tipo desta pista" in x for x in f["nao_sei"])


def test_tabela_dos_manuais_so_como_ponto_de_partida(tmp_path):
    from driverdna.setup.setup_completo import perfil, perfil_manual

    assert perfil_manual("Circuit de Spa-Francorchamps - Grand Prix Pits")["apoio"] == "médio"
    assert perfil_manual("Pista Inventada") is None
    assert perfil("Autodromo Nazionale Monza")["apoio"] == "médio"  # como no manual; a asa continua a ser a testada em pista
    table = SetupTable(tmp_path, CAR)
    f = gerar(CAR, "Circuit de Spa-Francorchamps - Grand Prix Pits", {"track_c": 25, "wet": False}, _setup(wing="6.5°"), table, [])
    assert f["perfil"]["manual"] and any("manual do iRacing pede apoio médio" in x for x in f["nao_sei"])
    asa = next(it for it in f["folha"] if it["nome"] == "Asa traseira")
    assert not asa["muda"]  # o manual não dá graus: sem um setup do jogo carregado, não se inventam
