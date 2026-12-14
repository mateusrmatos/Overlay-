"""Ciclos: o overlay tem ciclos (triangulos, aneis) mas a ARVORE de cada stream nunca tem.

Cada no escolhe UM so pai por stream (a origem da rota) e a condicao de viabilidade (DUAL) impede que dois nos se
escolham um ao outro quando o pai morre. Verifica-se isto de forma forte: de 0,1 em 0,1 s (0,2 s no denso3), seguindo
o pai de cada no ate ao servidor, NUNCA se volta a passar num no ja visitado (nem durante o failover).

Cenario 'triangulo' (so simulacao; figura para o relatorio):
      S1 --5ms-- X --5ms-- Z -- C1          X, Y, Z formam um triangulo (X-Y 5 ms, Y-Z 5 ms, X-Z 5 ms)
       \\30ms     |                          S1-Y e lenta (30 ms): Y e Z recebem o video por X
        \\______ Y -- C2                     Quando X morre, Y e Z perdem o pai ao mesmo tempo e cada um
                                             podia escolher o outro (ciclo Y<->Z). Nao pode.
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

from ottlib.importar import importar, le_arestas          # noqa: E402
from ottlib.sim import Sim, BOOT                          # noqa: E402
from ottlib.topology import Topology, from_edges          # noqa: E402
from test_fig1_denso import SERVE, WATCH                  # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
ARESTAS = [("S1", "X"), ("S1", "Y"), ("X", "Y"), ("X", "Z"), ("Y", "Z"), ("Z", "C1"), ("Y", "C2")]
ATRASOS = {("S1", "X"): 5, ("S1", "Y"): 30, ("X", "Y"): 5, ("X", "Z"): 5, ("Y", "Z"): 5, ("Z", "C1"): 1, ("Y", "C2"): 1}
T_KILL = 30.0


def tem_ciclo(pai):
    """pai: {no: pai ou None}. Devolve o ciclo (lista de nos) ou None, seguindo os pais a partir de cada no."""
    for n in pai:
        visto, x = [], n
        while x is not None and x in pai:
            if x in visto:
                return visto[visto.index(x):] + [x]
            visto.append(x)
            x = pai[x]
    return None


def pais(s, stream):
    out = {}
    for n, no in s.logic.items():
        if n == BOOT or no is None:
            continue
        r = no.rotas.get(stream)
        out[n] = None if r is None else r.origem
    return out


def triangulo():
    d = from_edges(ARESTAS)
    for l in d["links"]:
        l["delay_ms"] = ATRASOS[(l["a"], l["b"])]
    t = Topology(d)
    t.nodes["S1"]["streams"] = ["video1"]
    for c in ("C1", "C2"):
        t.nodes[c]["watch"] = ["video1"]
        t.nodes[c]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
    s.start_all(spread=0.1)
    return s


def varre(s, de, ate, passo, streams):
    """Avanca a simulacao e devolve os instantes em que algum stream tem ciclo nos pais."""
    maus, t = [], de
    while t < ate:
        s.run(t)
        for st in streams:
            c = tem_ciclo(pais(s, st))
            if c:
                maus.append((round(t, 1), st, c))
        t += passo
    return maus


def buraco(s, cliente, stream, desde):
    ts = [t for t, d, x in s.logs if d == cliente and x.startswith(f"DATA [{stream}]")]
    w = [t for t in ts if t >= desde - 0.5]
    return max(b - a for a, b in zip(w, w[1:]))


class TestDetetorDeCiclos(unittest.TestCase):
    """O detetor tem dentes: apanha ciclos sinteticos."""

    def test_apanha_ciclos(self):
        self.assertIsNotNone(tem_ciclo({"Y": "Z", "Z": "Y", "S1": None}))
        self.assertIsNotNone(tem_ciclo({"A": "B", "B": "C", "C": "A"}))
        self.assertIsNotNone(tem_ciclo({"A": "A"}))

    def test_nao_dispara_em_arvores(self):
        self.assertIsNone(tem_ciclo({"S1": None, "Y": "S1", "Z": "Y", "C1": "Z", "C2": "Y"}))
        self.assertIsNone(tem_ciclo({"S1": None, "Y": None, "Z": "Y"}))        # Y sem pai (rota perdida): nao e ciclo


class TestTriangulo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = triangulo()
        cls.s.kill("X", T_KILL)
        cls.maus = varre(cls.s, 2.0, 60.0, 0.1, ["video1"])

    def test_o_overlay_tem_ciclo_mas_a_arvore_nunca(self):
        self.assertEqual(self.maus, [])

    def test_antes_da_morte_Y_e_Z_recebem_por_X(self):
        """Confirma o cenario: o triangulo existe e o caminho rapido e por X (a ligacao S1-Y e lenta)."""
        s = triangulo()
        s.run(25.0)
        p = pais(s, "video1")
        self.assertEqual((p["X"], p["Y"], p["Z"]), ("S1", "X", "X"))

    def test_depois_da_morte_Y_vai_direto_ao_S1_e_Z_por_Y(self):
        p = pais(self.s, "video1")
        self.assertEqual((p["Y"], p["Z"], p["C1"], p["C2"]), ("S1", "Y", "Z", "Y"))

    def test_os_dois_clientes_recuperam_sem_bootstrapper(self):
        self.assertLess(buraco(self.s, "C1", "video1", T_KILL), 4.0)
        self.assertLess(buraco(self.s, "C2", "video1", T_KILL), 4.0)
        self.assertEqual(len([p for p in self.s.pacotes(para=BOOT) if p[0] > 15]), 0)

    def test_nenhum_cliente_recebe_o_mesmo_frame_duas_vezes(self):
        for c in ("C1", "C2"):
            fr = [x.split("#")[1].split()[0] for t, d, x in self.s.logs if d == c and x.startswith("DATA [video1]")]
            self.assertEqual(len(fr), len(set(fr)), c)


class TestCiclosNoDenso3(unittest.TestCase):
    """Malha com dezenas de ciclos: nenhum no de falhas simples ou duplas cria um ciclo na arvore de nenhuma stream."""

    def corre(self, kills):
        t = Topology(importar(os.path.join(CEN, "cenario3_core.xml"),
                              le_arestas(os.path.join(CEN, "fig1_denso3_overlay.txt"))))
        for n, st in SERVE.items():
            t.nodes[n]["streams"] = list(st)
        for n, st in WATCH.items():
            t.nodes[n]["watch"] = list(st)
            t.nodes[n]["no_transit"] = True
        s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
        s.start_all(spread=0.1)
        for n, at in kills:
            s.kill(n, at)
        return s

    def test_sem_ciclos_em_nenhuma_morte(self):
        streams = ["video1", "video2", "video3", "video4"]
        casos = [[], [("O2", 30)], [("O3", 30)], [("O5", 30)], [("O6", 30)], [("O7", 30)],
                 [("O2", 30), ("O7", 32)]]
        for kills in casos:
            s = self.corre(kills)
            self.assertEqual(varre(s, 2.0, 50.0, 0.2, streams), [], kills)


if __name__ == "__main__":
    unittest.main()
