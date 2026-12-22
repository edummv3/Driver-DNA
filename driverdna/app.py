"""Driver DNA - a app: uma janela com tudo (o estado em pista e o setup).

Abre-se pelo atalho do ambiente de trabalho (pythonw -m driverdna.app), sem
janela de comandos. O aspeto está em janela.html, servido só para este PC
(127.0.0.1, com uma chave no endereço) e mostrado pelo Edge numa janela própria,
com perfil à parte. Fechar essa janela não pára a gravação: a app só termina com
o botão Sair. Os relatórios são feitos num processo à parte para nunca atrapalhar
a gravação.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import referencia
from .garage61 import Erro61, Garage61
from .live import Ligacao, resumo
from .pistas import curto
from .setup import objetivo
from .setup.report import documento, estilo

AQUI = Path(__file__).resolve().parent
BASE = AQUI.parent
TITULO = "Driver DNA"
SEM_JANELA = 0x08000000  # CREATE_NO_WINDOW
COMANDOS = {"setup": "setup", "exemplo": "setup-demo"}
BAIXA_PRIORIDADE = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS: o relatório nunca tira tempo ao simulador
# O relatório também abre sozinho no browser; dentro da app os avisos são os da janela.
NA_APP = "<style>.avisos{display:none}</style></head>"


class App:
    def __init__(self, dados: Path, saida: Path, ligacao: Ligacao | None = None):
        self.dados, self.saida = Path(dados), Path(saida)
        self.lig = ligacao or Ligacao(self.dados)
        self.g61 = Garage61(self.dados)
        self.lig.em_pista = self.g61.em_pista
        self.ocupado = ""  # relatório que está a ser feito
        self.falhou = ""
        self.ficheiros = {"setup": self.saida / "driver-dna-setup.html", "exemplo": BASE / "relatorio-demo" / "driver-dna-setup.html"}
        self._trinco = threading.Lock()
        self.parar = threading.Event()  # só o pedido 'sair' fecha a app; fechar a janela não pára a gravação
        self._vistas, self._res, self._ultima = -1, {}, 0.0
        self._ficha = (0, {})  # (hora, o que o relatório diz de cada setup)
        self._feito_para = None  # os dados que já tentou pôr no relatório: com o mesmo erro não insiste

    def _relatorio(self, tipo: str) -> dict:
        f = self.ficheiros[tipo]
        if not f.exists():
            return {"existe": False}
        m = f.stat().st_mtime
        return {"existe": True, "versao": int(m), "quando": time.strftime("%d/%m às %H:%M", time.localtime(m)),
                "antigo": tipo != "exemplo" and m < self._dados_de()}

    def _dados_de(self) -> float:
        """Hora dos dados mais recentes: voltas, setup lido na garagem, ou uma versão nova da app."""
        ficheiros = [*(self.dados / "setup").glob("*/ultimo_setup.json"), objetivo.ficheiro(self.dados), AQUI / "setup" / "report.py", AQUI / "ui" / "estilo.css"]
        return max([self._ultima, referencia.marca(self.dados), *(f.stat().st_mtime for f in ficheiros if f.exists())])

    def _atualiza_sozinho(self):
        """Com a janela aberta, o relatório acompanha as voltas e a garagem sem ninguém pedir."""
        if self.ocupado or self.parar.is_set() or not self._res.get("com_setup"):
            return
        r, dados = self._relatorio("setup"), self._dados_de()
        if (not r["existe"] or r["antigo"]) and self._feito_para != dados:
            self._feito_para = dados
            self.pedir("relatorio/setup")

    def estado(self) -> dict:
        lig = self.lig
        with self._trinco:
            if lig.voltas_guardadas != self._vistas:
                self._vistas = lig.voltas_guardadas
                self._res = resumo(self.dados)
                self._ultima = max((f.stat().st_mtime for f in self.dados.rglob("*.csv.gz")), default=0.0)
            r = self._res
        self._atualiza_sozinho()
        vivo = lig.arranque if lig.estado != "fechado" else {}
        chave = f"{vivo['carro']}|{vivo['pista']}" if vivo.get("pista") else ""
        tipo = objetivo.ativo(self.dados, vivo["carro"], vivo["pista"]) if chave else ""
        setups = self._setups(r["setups"])
        com_voltas = any(s["voltas"] and s["chave"] == f"{chave}|{tipo}" for s in setups)
        return {"estado": lig.estado, "gravar": lig.gravar, "erro": lig.erro,
                "total": r["total"], "com_setup": r["com_setup"], "seguidas": r["seguidas"], "carro": r["carro"], "pista": r["pista"],
                "ultimas": [{"tempo": m["lap_time"], "limpa": bool(m.get("valid")), "motivo": m.get("motivo", "")} for m in r["ultimas"]],
                "vivo": chave, "vivo_tipo": tipo, "setups": setups, "sitios": self._sitios(setups, vivo if chave else None), "avisos": vivo.get("avisos", []),
                "novo": hash(json.dumps([chave, tipo, lig.leitura, vivo.get("completo"), vivo["mudancas"], vivo.get("avisos")], default=str)) % 10**9 + 1 if chave and not com_voltas and lig.novo.get("tipo", "") == tipo else 0,
                "ocupado": self.ocupado, "falhou": self.falhou, "relatorios": {t: self._relatorio(t) for t in COMANDOS}}

    def _setups(self, lista: list) -> list[dict]:
        """Os setups com voltas, mais os que foram abertos e ainda não as têm, com o que o relatório diz de cada um."""
        f = self.ficheiros["setup"].with_suffix(".json")
        m = f.stat().st_mtime_ns if f.exists() else 0
        if m != self._ficha[0]:
            try:
                self._ficha = (m, json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                self._ficha = (0, {})
        ficha = self._ficha[1]
        lista, tem = [dict(s) for s in lista], {s["chave"] for s in lista}
        lista += [{"chave": f"{c}|{p}|{t}", "carro": c, "pista": p, "tipo": t, "voltas": 0, "melhor": None, "quando": ""}
                  for c, p, t in objetivo.abertos(self.dados) if f"{c}|{p}|{t}" not in tem]
        mapas = {k.split("|")[1]: x["mapa"] for k, x in ficha.items() if x.get("mapa")}
        for s in lista:
            x = ficha.get(s["chave"])
            s["feito"] = x is not None
            s["estado"] = x["estado"] if x else "A preparar" if s["voltas"] else "Ainda sem voltas"
            s["mapa"] = mapas.get(s["pista"])
            s["nome"], s["tracado"] = curto(s["pista"])
            s["para"] = objetivo.ler(self.dados, s["carro"], s["pista"], s["tipo"])["nome"]
        return lista

    def _sitios(self, setups: list, vivo: dict | None) -> list[dict]:
        """Os carros e pistas onde se pode começar um setup: onde estás agora e aqueles de que já há voltas."""
        out: dict = {}
        for c, p in ([(vivo["carro"], vivo["pista"])] if vivo else []) + [(s["carro"], s["pista"]) for s in setups]:
            if (c, p) in out:
                continue
            o, aqui = objetivo.ler(self.dados, c, p), [s for s in setups if (s["carro"], s["pista"]) == (c, p)]
            nome, tracado = curto(p)
            out[(c, p)] = {"chave": f"{c}|{p}", "carro": c, "pista": p, "nome": nome, "tracado": tracado, "tipos": [s["tipo"] for s in aqui if s["tipo"]],
                           "por_escolher": sum(s["voltas"] for s in aqui if not s["tipo"]), "sugere": o["sugere"], "sugere_tipo": o["sugere_tipo"], "corrida_jogo": o["corrida_jogo"]}
        return list(out.values())

    def pedir(self, rota: str) -> bool:
        if rota == "sair":
            self.parar.set()
        elif rota.startswith("relatorio/") and rota[10:] in COMANDOS:
            with self._trinco:
                if self.ocupado:
                    return True
                self.ocupado, self.falhou = rota[10:], ""
            threading.Thread(target=self._gera, args=(rota[10:],), daemon=True).start()
        else:
            return False
        return True

    def referencia(self, rota: str, corpo: bytes) -> dict:
        """A volta de outro piloto (o relatório refaz-se sozinho a seguir) e a ligação à Garage 61."""
        try:
            p = json.loads(corpo)
            if rota == "garage61/ligar":
                self.g61.ligar(p["token"])
            elif rota == "garage61/testar":
                self.g61.testar()
            elif rota == "garage61/desligar":
                self.g61.desligar()
            elif rota == "objetivo":
                objetivo.escolher(self.dados, p["carro"], p["pista"], p["tipo"])
                self._outro_setup()
            elif rota == "abrir":
                objetivo.abrir(self.dados, p["carro"], p["pista"], p["tipo"])
                self._outro_setup()
            elif rota == "referencia/tirar":
                referencia.tirar(self.dados, p["carro"], p["pista"])
            else:
                referencia.guardar(self.dados, p["carro"], p["pista"], p.get("nome", ""), p["csv"])
            return {}
        except (referencia.ErroReferencia, Erro61) as exc:
            return {"erro": str(exc)}
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            traceback.print_exc()
            return {"erro": "Não consegui guardar."}

    def _outro_setup(self):
        self._vistas = -1  # as voltas antigas podem ter passado a ser deste setup
        self.lig.refaz()

    def _gera(self, tipo: str):
        inicio, ok = time.time(), False
        try:
            exe = Path(sys.executable).with_name("python.exe")
            exe = exe if exe.exists() else sys.executable
            p = subprocess.run([str(exe), "-m", "driverdna", COMANDOS[tipo], "--nao-abrir", "--dados", str(self.dados), "--saida", str(self.saida)],
                               cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               creationflags=SEM_JANELA | BAIXA_PRIORIDADE if os.name == "nt" else 0, timeout=600)
            print(f"[{tipo}] saída {p.returncode}\n{p.stdout}{p.stderr}")
            f = self.ficheiros[tipo]
            ok = p.returncode == 0 and f.exists() and f.stat().st_mtime >= inicio - 2
        except Exception:
            traceback.print_exc()
        self.falhou = "" if ok else tipo
        self.ocupado = ""


def servidor(app: App) -> tuple[ThreadingHTTPServer, str]:
    chave = secrets.token_urlsafe(18)

    class Pedido(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _rota(self) -> str | None:
            porta = self.server.server_address[1]
            if self.headers.get("Host") != f"127.0.0.1:{porta}" or not self.path.startswith(f"/{chave}/"):
                self.send_error(404)
                return None
            return self.path[len(chave) + 2:].split("?")[0]

        def _envia(self, corpo: bytes, tipo: str):
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)

        def do_GET(self):
            rota = self._rota()
            if rota is None:
                return
            if rota == "":
                html = (AQUI / "janela.html").read_text(encoding="utf-8").replace("/*ESTILO*/", estilo("saira.woff2"))
                self._envia(html.encode("utf-8"), "text/html; charset=utf-8")
            elif rota == "saira.woff2":
                self._envia((AQUI / "ui" / "saira.woff2").read_bytes(), "font/woff2")
            elif rota == "r/novo" and app.lig.novo:
                self._envia(documento([app.lig.novo]).replace("</head>", NA_APP, 1).encode("utf-8"), "text/html; charset=utf-8")
            elif rota == "estado":
                self._envia(json.dumps(app.estado(), ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            elif rota == "garage61":
                self._envia(json.dumps({"ligado": app.g61.ligado, "alcance": app.g61.alcance if app.g61.ligado else "", "nota": app.g61.nota}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            elif rota == "icone.ico":
                self._envia((AQUI / "icone.ico").read_bytes(), "image/x-icon")
            elif rota.startswith("r/") and rota[2:] in app.ficheiros and app.ficheiros[rota[2:]].exists():
                html = app.ficheiros[rota[2:]].read_text(encoding="utf-8").replace("</head>", NA_APP, 1)
                self._envia(html.encode("utf-8"), "text/html; charset=utf-8")
            else:
                self.send_error(404)

        def do_POST(self):
            rota = self._rota()
            if rota is None:
                return
            if rota in ("objetivo", "abrir", "referencia", "referencia/tirar", "garage61/ligar", "garage61/testar", "garage61/desligar"):
                n = int(self.headers.get("Content-Length") or 0)
                if n > referencia.MAX_BYTES:
                    self.close_connection = True
                    self.send_error(413)
                    return
                self._envia(json.dumps(app.referencia(rota, self.rfile.read(n)), ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            elif app.pedir(rota):
                self._envia(b"{}", "application/json")
            else:
                self.send_error(404)

    s = ThreadingHTTPServer(("127.0.0.1", 0), Pedido)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True, name="janela").start()
    return s, f"http://127.0.0.1:{s.server_address[1]}/{chave}/"


def abrir_janela(url: str, perfil: Path) -> subprocess.Popen | None:
    """Janela própria (Edge, ou Chrome se não houver). O processo só termina quando ela fecha."""
    for var, rel in (("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
                     ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
                     ("ProgramFiles", r"Google\Chrome\Application\chrome.exe")):
        exe = Path(os.environ.get(var, r"C:\Program Files")) / rel
        if exe.exists():
            return subprocess.Popen([str(exe), f"--app={url}", f"--user-data-dir={perfil}", "--window-size=1240,860", "--no-first-run",
                                     "--no-default-browser-check", "--disable-background-mode", "--disable-extensions", "--disable-sync",
                                     "--disable-features=msEdgeSidebarV2,msHubApps,Translate"])
    return None


def _registo():
    """Sem consola não há onde escrever: mensagens e erros vão para driver-dna.log."""
    f = BASE / "driver-dna.log"
    modo = "w" if f.exists() and f.stat().st_size > 1_000_000 else "a"
    sys.stdout = sys.stderr = open(f, modo, encoding="utf-8", buffering=1)
    print(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} app aberta")


def _ja_aberta(fundo: bool = False) -> bool:
    """Duas apps a gravar duplicavam as voltas: a segunda só traz a primeira para a frente (nunca com --fundo)."""
    k, u = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    k.CreateMutexW.restype = ctypes.c_void_p
    _ja_aberta.mutex = k.CreateMutexW(None, False, "DriverDNA.App")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    if fundo:  # quem abre a janela é sempre o piloto
        return True
    u.FindWindowW.restype = ctypes.c_void_p
    h = u.FindWindowW(None, TITULO)
    if h:
        u.ShowWindow(ctypes.c_void_p(h), 9)  # SW_RESTORE
        u.SetForegroundWindow(ctypes.c_void_p(h))
    else:  # a app está a gravar em fundo, sem janela: abre a janela dela
        try:
            abrir_janela(ENDERECO.read_text(encoding="utf-8").strip(), BASE / "janela")
        except OSError:
            pass
    return True


ENDERECO = BASE / "janela" / "endereco.txt"  # para o atalho abrir a janela da app que já está a gravar


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="driverdna.app")
    p.add_argument("--dados", type=Path, default=BASE / "dados")
    p.add_argument("--saida", type=Path, default=BASE / "relatorio")
    p.add_argument("--fundo", action="store_true", help="só grava, sem abrir a janela (arranque do Windows)")
    a = p.parse_args(argv)
    if _ja_aberta(a.fundo):
        return 0
    if sys.stdout is None:
        _registo()
    app = App(a.dados, a.saida)
    app.lig.start()
    s, url = servidor(app)
    try:
        ENDERECO.parent.mkdir(parents=True, exist_ok=True)
        ENDERECO.write_text(url, encoding="utf-8")
        if not a.fundo and abrir_janela(url, BASE / "janela") is None:
            ctypes.windll.user32.MessageBoxW(None, "Não encontrei o Edge nem o Chrome para mostrar a janela.", TITULO, 0x10)
        app.parar.wait()  # continua a gravar depois de fechares a janela
    finally:
        ENDERECO.unlink(missing_ok=True)
        app.lig.terminar(60)  # primeiro acabam de se guardar as voltas; a janela só se fecha quando a app deixa de responder
        s.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
