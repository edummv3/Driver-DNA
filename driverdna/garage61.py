"""Procura sozinha uma volta de referência na Garage 61, com o carro e a pista em que o piloto entrou.

Usa só a API oficial (https://garage61.net/developer) com o token pessoal do piloto:
- a API devolve apenas o que a conta dele pode ver. Sem uma aprovação extra da Garage 61 para a
  aplicação, isso são as voltas dele e as dos colegas de equipa;
- faz uma pesquisa por carro e pista e descarrega uma só volta, com um máximo de pedidos por dia. Se a Garage 61 pedir para
  esperar (429), espera;
- o token fica só neste PC, cifrado com a conta do Windows. Nunca vai para os registos,
  para o relatório nem para os ficheiros das voltas.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import referencia

API = "https://garage61.net/api/v1"
MARGEM = 0.02  # a referência é no máximo 2% mais rápida: a do recorde do mundo pouco ensina a quem está longe
OUTRA_VEZ_S = 1800.0  # sem resultado, só volta a perguntar pela mesma pista passado este tempo
ENTRE_S = 600.0  # mesmo com a melhor volta a baixar, uma pesquisa por pista de 10 em 10 minutos no máximo
PEDIDOS_DIA = 60  # a Garage 61 pede para não exagerar, senão desliga a integração; um dia normal gasta uns 10
VALE_S = 7 * 86400.0  # ao fim de uma semana procura uma referência mais recente
# pistas onde há sempre muitas voltas: se aí não aparecer nenhum desconhecido, é a chave que não deixa ver
CONHECIDAS = ("monza", "spa", "watkins")
ALCANCES = {
    "todos": "A chave funciona e deixa ver também voltas de outros pilotos, com telemetria. A app procura sozinha quando entras em pista.",
    "tempos": "A chave funciona e deixa ver tempos de outros pilotos, mas nas voltas que testei nenhum partilha a telemetria.",
    "equipa": "A chave funciona, mas só deixa ver as tuas voltas e as da tua equipa. Para ver as dos outros pilotos falta a Garage 61 aprovar esse acesso.",
    "incerto": "A chave funciona e deixa ver voltas de outros pilotos, mas não consegui confirmar se são só da tua equipa.",
    "": "A chave funciona, mas ainda não consegui testar que voltas deixa ver. Carrega em Testar outra vez daqui a pouco.",
}
SECO = 5.0  # % de água na pista até à qual a volta conta como em seco


class Erro61(Exception):
    """Mensagem para mostrar ao piloto."""


# -- token -----------------------------------------------------------------------
class _Blob(ctypes.Structure):
    _fields_ = [("n", ctypes.c_uint32), ("p", ctypes.POINTER(ctypes.c_char))]


def _dpapi(funcao: str, dados: bytes) -> bytes:
    """Cifra ou decifra com a conta do Windows: noutro PC ou noutra conta o ficheiro não serve de nada."""
    if os.name != "nt":
        raise Erro61("O token só se pode guardar no Windows.")
    buf = ctypes.create_string_buffer(dados, len(dados))
    dentro, fora = _Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    # 1 = CRYPTPROTECT_UI_FORBIDDEN: nunca abre janelas
    if not getattr(ctypes.windll.crypt32, funcao)(ctypes.byref(dentro), None, None, None, None, 1, ctypes.byref(fora)):
        raise Erro61("O Windows não conseguiu guardar o token.")
    try:
        return ctypes.string_at(fora.p, fora.n)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(fora.p, ctypes.c_void_p))


def cifra(token: str) -> bytes:
    return _dpapi("CryptProtectData", token.encode())


def decifra(dados: bytes) -> str:
    return _dpapi("CryptUnprotectData", dados).decode()


# -- escolher ----------------------------------------------------------------------
def _palavras(t) -> set:
    return set(re.findall(r"[a-z0-9]+", str(t or "").lower()))


def acha(itens: list, ident, nome: str) -> dict | None:
    """O carro ou a pista da Garage 61: pelo número do iRacing (se o nome não o desmentir) ou pelo nome."""
    itens = [i for i in itens if i.get("platform") == "iracing"]
    texto = lambda i: _palavras(f"{i.get('name', '')} {i.get('variant') or ''}")  # noqa: E731
    quero = _palavras(nome)
    for i in itens:
        if ident is not None and str(i.get("platform_id")) == str(ident) and any(len(p) > 3 for p in texto(i) & quero):
            return i
    iguais = [i for i in itens if texto(i) == quero]
    return iguais[0] if len(iguais) == 1 else None


def escolhe(voltas: list, eu: str, melhor: float, cond: dict) -> dict | None:
    """A volta mais rápida que ainda está ao alcance do piloto (até MARGEM) e, se houver, com a pista a uma
    temperatura parecida. Se todas estiverem mais longe, a mais próxima."""
    molhado = bool((cond.get("declared_wet") or 0) >= 0.5 or (cond.get("wetness") or 0) >= 3)
    boas = [v for v in voltas if v.get("canViewTelemetry") and v.get("clean", True) and not v.get("missing") and not v.get("incomplete")
            and (v.get("driver") or {}).get("slug") != eu and 0 < (v.get("lapTime") or 0) < melhor
            and ((v.get("trackWetness") or 0) > SECO) == molhado]
    alcance = [v for v in boas if v["lapTime"] >= melhor * (1 - MARGEM)]
    if not alcance:
        return max(boas, key=lambda v: v["lapTime"], default=None)
    t = cond.get("track_c")
    perto = [v for v in alcance if t is not None and v.get("trackTemp") is not None and abs(v["trackTemp"] - t) <= 8]
    return min(perto or alcance, key=lambda v: v["lapTime"])


# -- ligação -----------------------------------------------------------------------
class Garage61:
    def __init__(self, dados: Path, api: str = API):
        self.dados, self.api = Path(dados), api
        self.ficheiro = self.dados / "garage61" / "token.bin"
        self._f_alcance = self.ficheiro.with_name("alcance.txt")
        self.nota = ""  # o que aconteceu na última procura, em palavras do piloto
        self._eu: dict | None = None
        self._listas: dict = {}
        self._espera = 0.0  # a Garage 61 pediu para não perguntar antes desta hora
        self._tentou: dict = {}  # (carro, pista) -> (hora, melhor volta nessa altura)
        self._trinco = threading.Lock()

    # token
    @property
    def ligado(self) -> bool:
        return self.ficheiro.exists()

    def ligar(self, token: str) -> None:
        """Só guarda o token depois de a Garage 61 o aceitar."""
        token = str(token or "").strip()
        if not re.fullmatch(r"[\x21-\x7e]{8,4000}", token):
            raise Erro61("Isso não parece uma chave da Garage 61.")
        eu = json.loads(self._pede("/me", token=token))
        if "driving_data" not in (eu.get("apiPermissions") or []):
            raise Erro61("A chave é válida, mas a Garage 61 ainda não lhe deu acesso às voltas. Falta aprovarem \"Dados de direção\" (driving_data) "
                         "na tua aplicação. Quando estiver aprovado, cola a chave outra vez.")
        self.ficheiro.parent.mkdir(parents=True, exist_ok=True)
        self.ficheiro.write_bytes(cifra(token))
        self._eu, self.nota = eu, ""
        self.testar()

    @property
    def alcance(self) -> str:
        """Em palavras, o que a chave deixa ver, pelo último teste."""
        try:
            return ALCANCES.get(self._f_alcance.read_text(encoding="utf-8"), ALCANCES[""])
        except OSError:
            return ALCANCES[""]

    def testar(self) -> None:
        """Vê que voltas a chave deixa ver. Se o teste falhar, a chave continua ligada e o motivo fica na nota."""
        self._f_alcance.unlink(missing_ok=True)
        try:
            self._eu = json.loads(self._pede("/me"))
            self._f_alcance.write_text(self._mede_alcance(self._eu), encoding="utf-8")
            self.nota = ""
            self._tentou.clear()  # pode ter passado a ver mais: volta a procurar
        except Erro61 as exc:
            self.nota = str(exc)
        except Exception:
            traceback.print_exc()
            self.nota = "Houve um problema a ler a resposta da Garage 61."

    def _mede_alcance(self, eu: dict) -> str:
        """Uma só pesquisa em pistas muito usadas: há voltas de alguém que não seja ele nem um colega de equipa?"""
        pistas = [str(p["id"]) for p in self._lista("/tracks") if p.get("platform") == "iracing" and _palavras(p.get("name")) & set(CONHECIDAS)]
        if not pistas:
            return ""
        voltas = json.loads(self._pede("/laps", tracks=",".join(pistas), group="driver", limit=200)).get("items") or []
        meus, sei = {eu.get("slug")}, True
        for t in eu.get("teams") or []:
            membros = json.loads(self._pede("/teams/" + urllib.parse.quote(str(t["id"]), safe=""))).get("members")
            sei = sei and membros is not None  # a equipa pode esconder a lista
            meus |= {m.get("slug") for m in membros or []}
        outros = [v for v in voltas if (v.get("driver") or {}).get("slug") and v["driver"]["slug"] not in meus]
        if not outros:
            return "equipa"
        if not sei:
            return "incerto"
        return "todos" if any(v.get("canViewTelemetry") for v in outros) else "tempos"

    def desligar(self) -> None:
        self.ficheiro.unlink(missing_ok=True)
        self._f_alcance.unlink(missing_ok=True)
        self._eu, self.nota = None, ""

    def _conta(self) -> None:
        """Conta os pedidos do dia, também entre arranques da app, e pára no máximo."""
        f, hoje = self.ficheiro.with_name("pedidos.json"), time.strftime("%Y-%m-%d")
        try:
            dia, n = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            dia, n = hoje, 0
        n = int(n) if dia == hoje else 0
        if n >= PEDIDOS_DIA:
            raise Erro61("Por hoje a app já fez os pedidos que pode à Garage 61. Amanhã volta a procurar sozinha.")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps([hoje, n + 1]), encoding="utf-8")

    def _pede(self, rota: str, token: str | None = None, **params) -> bytes:
        if time.time() < self._espera:
            raise Erro61("A Garage 61 pediu para esperar um pouco. A app volta a tentar sozinha.")
        self._conta()
        url = self.api + rota + ("?" + urllib.parse.urlencode(params) if params else "")
        r = urllib.request.Request(url, headers={"User-Agent": "DriverDNA"})
        # 'unredirected': se a resposta mandar para outro endereço, o token não vai atrás
        r.add_unredirected_header("Authorization", f"Bearer {token or decifra(self.ficheiro.read_bytes())}")
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                corpo = resp.read(referencia.MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                try:
                    s = float(exc.headers.get("Retry-After") or 60)
                except ValueError:
                    s = 60.0
                self._espera = time.time() + s + 2
                raise Erro61("A Garage 61 pediu para esperar um pouco. A app volta a tentar sozinha.") from None
            if exc.code == 401:
                raise Erro61("A Garage 61 não aceitou a chave. Copia-a outra vez da página da tua aplicação.") from None
            if exc.code == 403:
                raise Erro61("A Garage 61 não deixa a app ver isto com a tua conta.") from None
            raise Erro61(f"A Garage 61 respondeu com um erro ({exc.code}).") from None
        except OSError:
            raise Erro61("Não consegui falar com a Garage 61. Vê a ligação à internet.") from None
        if len(corpo) > referencia.MAX_BYTES:
            raise Erro61("A Garage 61 devolveu um ficheiro grande demais.")
        return corpo

    def _lista(self, rota: str) -> list:
        if rota not in self._listas:
            self._listas[rota] = json.loads(self._pede(rota)).get("items") or []
        return self._listas[rota]

    # procurar
    def em_pista(self, meta: dict) -> None:
        """Chamado de tempos a tempos com o carro no jogo; nunca prende a telemetria."""
        if not self.ligado or not meta.get("car") or not meta.get("track") or not self._trinco.acquire(blocking=False):
            return

        def corre():
            try:
                self.procura(dict(meta))
            finally:
                self._trinco.release()

        threading.Thread(target=corre, daemon=True, name="garage61").start()

    def procura(self, meta: dict) -> bool:
        """Guarda uma referência nova para este carro e pista, se fizer falta. True se guardou."""
        carro, pista = meta["car"], meta["track"]
        try:
            melhor = referencia.melhor_tempo(self.dados, carro, pista)
            if melhor is None:
                self.nota = "Quando fizeres uma volta limpa, a app procura a de um piloto um pouco mais rápido."
                return False
            info = referencia.informacao(self.dados, carro, pista)
            if info and info.get("origem") != "garage61":
                return False  # a que o piloto escolheu à mão fica
            agora = time.time()
            if info and (info.get("tempo") or 0) < melhor and agora - info.get("hora", 0) < VALE_S:
                return False
            hora, antes = self._tentou.get((carro, pista), (0.0, None))
            if agora < self._espera or agora - hora < (OUTRA_VEZ_S if antes == melhor else ENTRE_S):
                return False
            self._tentou[(carro, pista)] = (agora, melhor)
            self.nota = "A procurar uma volta de referência na Garage 61."
            if self._eu is None:
                self._eu = json.loads(self._pede("/me"))
            c, p = acha(self._lista("/cars"), meta.get("car_id"), carro), acha(self._lista("/tracks"), meta.get("track_id"), pista)
            if not c or not p:
                raise Erro61(f"Não encontrei {'este carro' if not c else 'esta pista'} na Garage 61.")
            voltas = json.loads(self._pede("/laps", cars=c["id"], tracks=p["id"], group="driver", lapTypes=1, maxLapTime=f"{melhor:.3f}")).get("items") or []
            v = escolhe(voltas, self._eu.get("slug", ""), melhor, meta.get("cond") or {})
            if v is None:
                raise Erro61("Na Garage 61 não há, entre as voltas que a app pode ver, uma mais rápida do que a tua com a telemetria partilhada. "
                             "Sem uma autorização extra da Garage 61, a app só vê as tuas voltas e as dos teus colegas de equipa.")
            texto = self._pede("/laps/" + urllib.parse.quote(str(v["id"]), safe="") + "/csv").decode("utf-8", "replace")
            referencia.guardar(self.dados, carro, pista, "", texto, origem="garage61", tempo=v["lapTime"], hora=agora,
                               volta=str(v["id"]), track_c=v.get("trackTemp"), combustivel=v.get("fuelLevel"))
            self.nota = ""
            return True
        except (Erro61, referencia.ErroReferencia) as exc:
            self.nota = str(exc)
        except Exception:
            traceback.print_exc()
            self.nota = "Houve um problema a ler a resposta da Garage 61."
        return False
