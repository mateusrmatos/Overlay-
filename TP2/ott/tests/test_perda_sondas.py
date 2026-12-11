"""Perda estimada: sondas enviadas a um vizinho que estava morto nao contam como perda.

Observado no CORE: depois de o O5 morrer e voltar, o O3 via O5 com perda 12-19 % (custo 25-40 ms) durante ~25 s,
sem haver perda real: as sondas HELLO enviadas enquanto o O5 estava em baixo expiravam depois de ele regressar.
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib.sim import Sim                       # noqa: E402
from test_fig1 import topo, CLIENTES             # noqa: E402


def corre(kill_at=40.0, volta_at=50.0, ate=90.0, amostra=0.5, tempo_final=None):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1"]
    for c in CLIENTES:
        t.nodes[c]["watch"] = ["video1"]
        t.nodes[c]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    s.kill("O5", kill_at)
    s.restart("O5", volta_at)
    amostras = []                                 # perda que o O3 estima do O5 depois do regresso
    tt = volta_at
    while tt < ate:
        tt += amostra
        s.run(tt)
        v = s.logic["O3"].vizinhos["O5"]
        if v.alive:
            amostras.append((tt, v.loss))
    return s, amostras


class TestPerdaAposRegresso(unittest.TestCase):
    def test_regresso_de_vizinho_nao_conta_como_perda(self):
        _, amostras = corre()
        self.assertTrue(amostras)
        pior = max(l for _, l in amostras)
        self.assertLess(pior, 0.02, f"perda espuria depois do regresso: {pior:.3f}")

    def test_regresso_de_vizinho_caido_nao_diz_que_nao_tinha_caido(self):
        s, _ = corre()
        for c in ("C4", "C5"):                       # suspeitaram do O5 e depois deram-no como caido
            textos = [t for (_, dono, t) in s.logs if dono == c]
            self.assertTrue(any("O5 CAIU" in t for t in textos))
            self.assertFalse(any("nao tinha caido" in t for t in textos), f"{c}: mensagem contraditoria apos CAIU")

    def test_vizinho_saudavel_sem_perda(self):
        t = topo()
        t.nodes["S1"]["streams"] = ["video1"]
        s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
        s.start_all(spread=0.1)
        s.run(60.0)
        for n, logic in s.logic.items():
            if logic is None or n == "BOOT":
                continue
            for v in logic.vizinhos.values():
                self.assertLess(v.loss, 0.02, f"{n}->{v.name} perda {v.loss:.3f}")


if __name__ == "__main__":
    unittest.main()
