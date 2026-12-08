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
