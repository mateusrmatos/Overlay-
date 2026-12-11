"""Metrica: opcao --sem-perda (loss_aware=False) e modo por saltos, usadas nas experiencias A/B (experiencias.py)."""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, RAIZ)

from ottlib import core                                    # noqa: E402
import experiencias as E                                   # noqa: E402
from ottlib.sim import Sim                                 # noqa: E402


def no(**kw):
    n = core.Node("O3", ("10.0.20.21", 9000), **kw)
    v = core.Vizinho("O2", ("10.0.24.20", 5000))
    v.alive, v.srtt, v.loss = True, 0.010, 0.20           # RTT 10 ms (5 ms de ida), 20% de perda
    n.vizinhos["O2"] = v
    return n


class TestCustoLigacao(unittest.TestCase):
    def test_com_perda_o_custo_sobe_muito(self):
        self.assertGreater(no().custo_ligacao("O2"), 40.0)         # 5/(0.8) + 200*0.2 = 46.25 ms

    def test_sem_perda_so_conta_o_atraso(self):
        self.assertAlmostEqual(no(loss_aware=False).custo_ligacao("O2"), 5.0)

    def test_saltos_dao_custo_1_seja_qual_for_o_atraso_e_a_perda(self):
        self.assertEqual(no(metric="hops").custo_ligacao("O2"), 1.0)


class TestExperiencias(unittest.TestCase):
    def _entregues(self, aware, perda):
        t = E.topologia(perda={("O6", "O7"): perda})
        s = Sim(t, seed=1, node_opts={"data_interval": 0.1, "keepalive_dados": True, "loss_aware": aware})
        s.start_all(spread=0.1)
        s.run(150.0)
        return E.entregues(s, "C3", "video1", 90.0, 150.0)

    def test_com_20_por_cento_de_perda_a_metrica_com_perda_entrega_mais(self):
        com, sem = self._entregues(True, 0.20), self._entregues(False, 0.20)
        self.assertGreaterEqual(com, 590)                          # desvia-se da ligacao ruim
        self.assertLess(sem, 540)                                  # continua nela e perde ~20%

    def test_sem_perda_na_rede_as_duas_metricas_sao_equivalentes(self):
        self.assertEqual(self._entregues(True, 0.0), self._entregues(False, 0.0))


if __name__ == "__main__":
    unittest.main()
