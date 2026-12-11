"""Failover simultaneo de dois vizinhos que dependem da mesma origem morta: nao pode haver ciclo.

Cenario (observado no simulador): O5 e O6 recebem o video1 do O7; com a ligacao O3-O5 lenta o O5 prefere o O7.
Quando o O7 morre, ambos suspeitam ao mesmo tempo. Com a distancia viavel calculada sobre o custo ATUAL
(ruidoso) o O5 escolhia o O6 e o O6 escolhia o O5: cada um ficava a espera do outro ~10 s (ate as rotas expirarem).
A distancia viavel (DUAL) e o menor custo que a rota ja teve; dois nos nao podem escolher-se mutuamente.
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib.sim import Sim                       # noqa: E402
from test_fig1 import topo, CLIENTES             # noqa: E402

QUEREM = {"C1": ["video1", "video3"], "C2": ["video1", "video2"], "C3": ["video1", "video4"],
          "C4": ["video3"], "C5": ["video1", "video3"]}          # C5 quer video1: rota do O5 ATIVA


def corre(o3_o5_ms=10.0, kill_at=40.0, ate=75.0):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1", "video2"]
    t.nodes["S2"]["streams"] = ["video3", "video4"]
    for c in CLIENTES:
        t.nodes[c]["watch"] = QUEREM.get(c, [])
        t.nodes[c]["no_transit"] = True
    for lk in t.links:
        if {lk["a"], lk["b"]} == {"O3", "O5"}:
            lk["delay_ms"] = o3_o5_ms
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    s.kill("O7", kill_at)
    s.run(ate)
    return s


def buraco(s, cliente, stream, kill_at=40.0):
    ts = [t for t, d, x in s.logs if d == cliente and x.startswith(f"DATA [{stream}]")]
    w = [t for t in ts if t >= kill_at - 0.5]
    return max(b - a for a, b in zip(w, w[1:]))


class TestSemCicloNoFailover(unittest.TestCase):
    def test_vizinhos_nao_se_escolhem_um_ao_outro(self):
        s = corre()
        falhas = [(t, d, x) for t, d, x in s.logs
                  if 40 <= t <= 50 and "failover da rota video1" in x
                  and ((d == "O5" and "nova origem O6" in x) or (d == "O6" and "nova origem O5" in x))]
        # no maximo um dos dois pode escolher o outro (o outro ja tera mudado para uma origem viavel)
        self.assertLess(len(falhas), 2, f"ciclo O5<->O6: {falhas}")

    def test_buraco_curto(self):
        s = corre()
        self.assertLess(buraco(s, "C3", "video1"), 4.0)        # com o ciclo eram ~10.8 s


if __name__ == "__main__":
    unittest.main()
