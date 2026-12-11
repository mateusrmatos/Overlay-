"""--no-transit: um cliente (ponta) nunca anuncia rotas nem faz de rele, nem apos um REJOIN."""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from ottlib.importar import importar, le_arestas          # noqa: E402
from ottlib.sim import Sim                                # noqa: E402
from ottlib.topology import Topology                      # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
CLIENTES = ("C1", "C2", "C3", "C4", "C5")


def corre(overlay, kills, ate=90):
    t = Topology(importar(os.path.join(CEN, "cenario3_core.xml"), le_arestas(os.path.join(CEN, overlay))))
    t.nodes["S1"]["streams"] = ["video1", "video2"]
    t.nodes["S2"]["streams"] = ["video3", "video4"]
    for c in CLIENTES:
        t.nodes[c]["watch"] = ["video1", "video2", "video3", "video4"]
        t.nodes[c]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    for n, at in kills:
        s.kill(n, at)
    s.run(ate)
    return s


class TestNoTransit(unittest.TestCase):
    def test_cliente_nunca_envia_advert_nem_data(self):
        for overlay, kills in (("fig1_overlay.txt", []), ("fig1_denso_overlay.txt", [("O7", 60.0), ("O5", 62.0)]),
                               ("fig1_overlay.txt", [("O7", 60.0), ("O5", 62.0)])):
            s = corre(overlay, kills)
            for c in CLIENTES:
                self.assertEqual(len(s.pacotes(de=c, tipo=5)), 0, f"{c} anunciou rotas ({overlay}, {kills})")
                self.assertEqual(len(s.pacotes(de=c, tipo=12)), 0, f"{c} reencaminhou DATA ({overlay}, {kills})")

    def test_apos_rejoin_o_cliente_continua_so_a_consumir(self):
        """C5 perde O5 e O7, faz REJOIN, ganha vizinhos novos, e mesmo assim nao serve de ponte."""
        s = corre("fig1_denso_overlay.txt", [("O7", 60.0), ("O5", 62.0)])
        self.assertGreaterEqual(len([p for p in s.pacotes(para="BOOT") if p[0] > 60]), 1)   # houve REJOIN
        self.assertEqual(len(s.pacotes(de="C5", tipo=5)), 0)


if __name__ == "__main__":
    unittest.main()
