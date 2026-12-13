"""Um salto subito de latencia (ex.: netem de 2-5 s) cala os vizinhos mais de dead_after (3 s) mas eles NAO morreram.

Observado no simulador: o C1 (unico vizinho: O3) dava o O3 como caido aos 3 s, julgava-se isolado e pedia REJOIN ao
bootstrapper por engano. Agora so pede se o silencio total durar REJOIN_CONFIRM (10 s): o vizinho lento volta a dar
sinal e o bootstrapper nunca e contactado.
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib import wire                                  # noqa: E402
from ottlib.sim import Sim, BOOT                         # noqa: E402
from test_fig1 import topo, CLIENTES                     # noqa: E402

QUEREM = {"C1": ["video1", "video3"], "C2": ["video1", "video2"], "C3": ["video1", "video4"],
          "C4": ["video2", "video3"], "C5": ["video1", "video2", "video3", "video4"]}
RAMOS_C1 = [{"O3", "C1"}, {"O2", "O3"}, {"O3", "O5"}]          # todos os ramos que levam ao C1


def corre(latencia_ms, salto_at=40.0, ate=130.0):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1", "video2"]
    t.nodes["S2"]["streams"] = ["video3", "video4"]
    for c in CLIENTES:
        t.nodes[c]["watch"] = QUEREM[c]
        t.nodes[c]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
    s.start_all(spread=0.1)
    s.run(salto_at)
    for lk in t.links:
        if {lk["a"], lk["b"]} in RAMOS_C1:
            lk["delay_ms"] = latencia_ms
    s.run(ate)
    return s


def pedidos_ao_bootstrapper(s):
    return [p for p in s.trace if p[3] == wire.T_REJOIN and p[5] == "enviado" and p[2] == BOOT]


class TestSaltoDeLatencia(unittest.TestCase):
    def test_salto_de_latencia_nao_incomoda_o_bootstrapper(self):
        for ms in (2000, 3000, 5000):
            with self.subTest(latencia_ms=ms):
                s = corre(ms)
                self.assertEqual(pedidos_ao_bootstrapper(s), [], "REJOIN indevido: o vizinho so estava lento")

    def test_continua_a_receber_depois_do_salto(self):
        s = corre(5000)
        n = sum(1 for t, d, x in s.logs if d == "C1" and x.startswith("DATA [video1]") and 100 <= t < 130)
        self.assertGreaterEqual(n, 250)                 # ~300 em 30 s a 10/s


if __name__ == "__main__":
    unittest.main()
