"""Cenario denso: Figura 1 (+S2) com uma segunda ligacao para cada cliente e para o S1.

O underlay e o do CORE (cenario3_core.xml); so o overlay muda (cenarios/fig1_denso_overlay.txt).
Mostra a diferenca em relacao ao cenario base: sem pontos unicos de falha para os clientes,
o overlay recupera sozinho e o bootstrapper nao e contactado.
"""
import json
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

from ottlib.importar import importar, le_arestas          # noqa: E402
from ottlib.sim import Sim                                # noqa: E402
from ottlib.topology import Topology                      # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
SERVE = {"S1": ["video1", "video2"], "S2": ["video3", "video4"]}
WATCH = {"C1": ["video1", "video3"], "C2": ["video1", "video2"], "C3": ["video1", "video4"],
         "C4": ["video2", "video3"], "C5": ["video1", "video2", "video3", "video4"]}
T_KILL, FIM = 60.0, 90.0


def topo(denso):
    nome = "fig1_denso_overlay.txt" if denso else "fig1_overlay.txt"
    return Topology(importar(os.path.join(CEN, "cenario3_core.xml"), le_arestas(os.path.join(CEN, nome))))


def corre(denso, kills):
    t = topo(denso)
    for n, s in SERVE.items():
        t.nodes[n]["streams"] = list(s)
    for n, s in WATCH.items():
        t.nodes[n]["watch"] = list(s)
        t.nodes[n]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
    s.start_all(spread=0.1)
    for n, at in kills:
        s.kill(n, at)
    s.run(FIM)
    return s


def pior_buraco(s):
    """Maior intervalo sem DATA, por (cliente, stream), desde a primeira morte ate ao fim da simulacao."""
    pior = 0.0
    for c, streams in WATCH.items():
        for st in streams:
            ts = [t for t, d, x in s.logs if d == c and x.startswith(f"DATA [{st}]")]
            w = [t for t in ts if t >= T_KILL - 0.5] + [FIM]
            pior = max(pior, max(b - a for a, b in zip(w, w[1:])))
    return pior


def contactos_ao_bootstrapper(s):
    return len([p for p in s.pacotes(para="BOOT") if p[0] > 15])        # depois do arranque


class TestTopologiaDensa(unittest.TestCase):
    def test_ficheiro_json_esta_em_dia_com_o_importador(self):
        with open(os.path.join(CEN, "fig1_denso.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), importar(os.path.join(CEN, "cenario3_core.xml"),
                                                    le_arestas(os.path.join(CEN, "fig1_denso_overlay.txt"))))

    def test_20_ligacoes_e_todos_com_pelo_menos_2_vizinhos(self):
        t = topo(True)
        self.assertEqual(len(t.links), 20)                       # 14 do cenario base + 6 redundantes
        for n, viz in t.tabela_vizinhos().items():
            self.assertGreaterEqual(len(viz), 2, n)
        for n in ("O2", "O3", "O5", "O6", "O7"):
            self.assertGreaterEqual(len(t.tabela_vizinhos()[n]), 3, n)   # N=3 sugerido no guiao

    def test_ligacoes_do_cenario_base_ficam_iguais(self):
        base = {frozenset((l["a"], l["b"])): l["delay_ms"] for l in topo(False).links}
        denso = {frozenset((l["a"], l["b"])): l["delay_ms"] for l in topo(True).links}
        for k, v in base.items():
            self.assertEqual(denso[k], v)


class TestResiliencia(unittest.TestCase):
    def test_sem_falhas_nao_toca_no_bootstrapper_nem_ha_buracos(self):
        s = corre(True, [])
        self.assertEqual(contactos_ao_bootstrapper(s), 0)
        self.assertLess(pior_buraco(s), 0.5)

    def test_morte_de_qualquer_intermedio_recupera_sozinha(self):
        """Nenhum intermedio e ponto unico de falha: 0 contactos ao bootstrapper e todos os fluxos voltam."""
        for no in ("O2", "O3", "O5", "O6", "O7"):
            s = corre(True, [(no, T_KILL)])
            self.assertEqual(contactos_ao_bootstrapper(s), 0, no)
            self.assertLess(pior_buraco(s), 5.0, no)

    def test_duas_mortes_O2_e_O7_recuperam_sem_bootstrapper(self):
        s = corre(True, [("O2", T_KILL), ("O7", T_KILL + 2.0)])
        self.assertEqual(contactos_ao_bootstrapper(s), 0)
        self.assertLess(pior_buraco(s), 6.0)

    def test_contraste_com_o_cenario_base(self):
        """Matar o O5: no cenario base C4 e C5 ficam isolados e precisam do REJOIN; no denso nao."""
        base = corre(False, [("O5", T_KILL)])
        denso = corre(True, [("O5", T_KILL)])
        self.assertGreaterEqual(contactos_ao_bootstrapper(base), 1)
        self.assertEqual(contactos_ao_bootstrapper(denso), 0)
        self.assertGreater(pior_buraco(base), 9.0)               # REJOIN so atua apos a confirmacao (10 s)
        self.assertLess(pior_buraco(denso), pior_buraco(base))


if __name__ == "__main__":
    unittest.main()
