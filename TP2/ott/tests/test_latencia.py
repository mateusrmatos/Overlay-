"""Latencia alta numa ligacao da arvore (o professor vai pO-la com netem: 500 ms, 1 s).

Um aumento de latencia NAO e uma morte: nenhum no pode ser dado como caido, a stream tem de
reencaminhar-se pelo caminho mais barato e nao pode haver oscilacoes entre caminhos.
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib import wire               # noqa: E402
from ottlib.sim import Sim            # noqa: E402
from test_fig1 import topo            # noqa: E402


def corre(extra, atraso_ms, par=("O2", "O7"), ate=100.0):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1"]
    t.nodes["C3"]["watch"] = ["video1"]
    s = Sim(t, node_opts={"data_interval": 0.04, "keepalive_dados": extra})
    s.start_all(spread=0.1)
    s.run(20.0)
    for l in t.links:
        if {l["a"], l["b"]} == set(par):
            l["delay_ms"] = atraso_ms
    s.run(ate)
    return s


def trocas_de_origem(s, no, desde):
    return [x for x in s.logs if x[1] == no and x[0] >= desde and
            ("troca por atraso" in x[2] or "melhor rota" in x[2] or "failover" in x[2])]


class TestLatenciaAlta(unittest.TestCase):
    def test_nenhum_no_e_dado_como_caido(self):
        for extra in (False, True):
            for atraso in (500, 1000, 1500):
                with self.subTest(extra=extra, atraso_ms=atraso):
                    s = corre(extra, atraso)
                    mortes = [x for x in s.logs if x[0] >= 20 and "CAIU" in x[2]]
                    self.assertEqual(mortes, [], f"nos dados como caidos: {mortes[:3]}")

    def test_stream_continua_e_muda_para_o_caminho_mais_barato(self):
        for extra in (False, True):
            with self.subTest(extra=extra):
                s = corre(extra, 1000)
                dados = [x[0] for x in s.logs if x[1] == "C3" and x[2].startswith("DATA [")]
                self.assertTrue(any(t > 90 for t in dados), "o C3 deixou de receber video")
                self.assertEqual(s.logic["O6"].rotas["video1"].origem, "O5")   # fora da ligacao lenta

    def test_sem_oscilacoes(self):
        for extra in (False, True):
            with self.subTest(extra=extra):
                s = corre(extra, 1000)
                self.assertLessEqual(len(trocas_de_origem(s, "O6", 20.0)), 2,
                                     [x[2] for x in trocas_de_origem(s, "O6", 20.0)])

    def test_suspeita_sem_alternativa_nao_larga_a_origem(self):
        """Ligacao ativa O2-O3 com 1 s: o O3 suspeita do O2 mas nao tem alternativa viavel. Tem de manter
        a origem (senao descartava os DATA ainda a chegar e fazia DEACTIVATE ao O2) e nao ha mortes."""
        t = topo()
        t.nodes["S1"]["streams"] = ["video1"]
        t.nodes["C1"]["watch"] = ["video1"]
        t.nodes["C1"]["no_transit"] = True
        s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
        s.start_all(spread=0.1)
        s.run(20.0)
        for l in t.links:
            if {l["a"], l["b"]} == {"O2", "O3"}:
                l["delay_ms"] = 1000
        s.run(80.0)
        self.assertEqual([x for x in s.logs if x[0] >= 20 and "CAIU" in x[2]], [])
        self.assertEqual([x for x in s.logs if x[1] == "O3" and 20 <= x[0] < 23 and "perdeu a origem" in x[2]], [])
        deact = [p for p in s.trace if 20 <= p[0] < 23.5 and p[3] == wire.T_DEACTIVATE and p[1] == "O3" and p[2] == "O2"]
        self.assertEqual(deact, [])
        dados = [x[0] for x in s.logs if x[1] == "C1" and x[2].startswith("DATA [")]
        self.assertTrue(any(t > 70 for t in dados), "o C1 deixou de receber video")
        w = [x for x in dados if x >= 19]
        self.assertLess(max(b - a for a, b in zip(w, w[1:])), 1.5)

    def test_morte_real_continua_a_ser_detetada(self):
        s = topo()
        s.nodes["S1"]["streams"] = ["video1"]
        s.nodes["C3"]["watch"] = ["video1"]
        sim = Sim(s, node_opts={"data_interval": 0.04, "keepalive_dados": True})
        sim.start_all(spread=0.1)
        sim.kill("O7", 20.0)
        sim.run(60.0)
        mortes = [x for x in sim.logs if x[1] == "O6" and "O7 CAIU" in x[2]]
        self.assertTrue(mortes, "O6 nunca deu o O7 como caido")
        dados = [x[0] for x in sim.logs if x[1] == "C3" and x[2].startswith("DATA [")]
        antes = [t for t in dados if 19.0 <= t <= 22.5]
        self.assertTrue(max(b - a for a, b in zip(antes, antes[1:])) < 1.5)


if __name__ == "__main__":
    unittest.main()
