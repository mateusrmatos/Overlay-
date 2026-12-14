"""Cenario denso3: Figura 1 (+S2) em que TODOS os nos tem pelo menos 3 vizinhos (N=3 sugerido no guiao).

Mesmo underlay do CORE (cenario3_core.xml); o overlay (cenarios/fig1_denso3_overlay.txt) acrescenta ao denso uma terceira
ligacao para cada cliente e para cada servidor (C1-O5, C2-O3, C3-O5, C4-O2, C5-O6, S1-O7, S2-O5): 27 ligacoes.
Compara-se com o denso (>= 2 vizinhos): mais vizinhos = mais alternativas = buracos mais curtos, ao custo de mais controlo.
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
from test_fig1_denso import SERVE, WATCH, T_KILL, pior_buraco, contactos_ao_bootstrapper   # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
FIM = 90.0


def topo(nome):
    return Topology(importar(os.path.join(CEN, "cenario3_core.xml"), le_arestas(os.path.join(CEN, nome))))


def corre(nome, kills):
    t = topo(nome)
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


class TestTopologiaDenso3(unittest.TestCase):
    def test_ficheiro_json_esta_em_dia_com_o_importador(self):
        with open(os.path.join(CEN, "fig1_denso3.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), importar(os.path.join(CEN, "cenario3_core.xml"),
                                                    le_arestas(os.path.join(CEN, "fig1_denso3_overlay.txt"))))

    def test_27_ligacoes_e_todos_com_pelo_menos_3_vizinhos(self):
        t = topo("fig1_denso3_overlay.txt")
        self.assertEqual(len(t.links), 27)                       # 20 do denso + 7 novas
        for n, viz in t.tabela_vizinhos().items():
            self.assertGreaterEqual(len(viz), 3, n)              # N=3 sugerido no guiao: TODOS os nos

    def test_ligacoes_do_denso_ficam_iguais(self):
        a = {frozenset((l["a"], l["b"])): l["delay_ms"] for l in topo("fig1_denso_overlay.txt").links}
        b = {frozenset((l["a"], l["b"])): l["delay_ms"] for l in topo("fig1_denso3_overlay.txt").links}
        for k, v in a.items():
            self.assertEqual(b[k], v)


class TestResiliencia(unittest.TestCase):
    def test_sem_falhas_todos_recebem_sem_buracos_nem_bootstrapper(self):
        s = corre("fig1_denso3_overlay.txt", [])
        self.assertEqual(contactos_ao_bootstrapper(s), 0)
        self.assertLess(pior_buraco(s), 0.5)

    def test_morte_de_qualquer_intermedio_recupera_sozinha_e_depressa(self):
        for no in ("O2", "O3", "O5", "O6", "O7"):
            s = corre("fig1_denso3_overlay.txt", [(no, T_KILL)])
            self.assertEqual(contactos_ao_bootstrapper(s), 0, no)
            self.assertLess(pior_buraco(s), 3.5, no)

    def test_duas_mortes_O2_e_O7_recuperam_sem_bootstrapper(self):
        s = corre("fig1_denso3_overlay.txt", [("O2", T_KILL), ("O7", T_KILL + 2.0)])
        self.assertEqual(contactos_ao_bootstrapper(s), 0)
        self.assertLess(pior_buraco(s), 3.0)

    def test_mais_vizinhos_dao_buracos_mais_curtos_que_o_denso(self):
        """O7 e O5 eram os piores casos do denso (4,4 s); com 3 vizinhos por no ficam muito abaixo."""
        for kills in ([("O7", T_KILL)], [("O5", T_KILL)], [("O2", T_KILL), ("O7", T_KILL + 2.0)]):
            d2 = pior_buraco(corre("fig1_denso_overlay.txt", kills))
            d3 = pior_buraco(corre("fig1_denso3_overlay.txt", kills))
            self.assertLess(d3, d2, kills)

    def test_o_custo_e_mais_controlo(self):
        """Trade-off: mais ligacoes = mais HELLO por segundo na rede (mede-se, nao se esconde)."""
        def hello_por_s(nome):
            s = corre(nome, [])
            return len([p for p in s.pacotes(tipo=3) if 20 <= p[0] < 50]) / 30.0
        self.assertGreater(hello_por_s("fig1_denso3_overlay.txt"), hello_por_s("fig1_denso_overlay.txt"))


if __name__ == "__main__":
    unittest.main()
