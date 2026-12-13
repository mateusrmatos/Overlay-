"""ACTIVATE/DEACTIVATE sobre UDP (sem ACK): perdas nao podem deixar ramos ativos nem clientes sem stream.

O soft state (refresh do ACTIVATE de 3 em 3 s e expiracao de destinos ao fim de 9 s) tem de funcionar
tambem na baseline, nao so com o extra de keepalive.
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


def sim(extra, perde_tipo=None, ate=0.0):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1"]
    t.nodes["C3"]["watch"] = ["video1"]
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": extra})
    if perde_tipo is not None:
        original = s._send

        def _send(de, dst, data, _o=original):
            if data[1] in perde_tipo:
                return
            return _o(de, dst, data)
        s._send = _send
    return s, t


def dados_enviados(s, de, para, desde, ate):
    return [p for p in s.trace if p[1] == de and p[2] == para and p[3] == wire.T_DATA
            and p[5] == "enviado" and desde <= p[0] < ate]


class TestSoftState(unittest.TestCase):
    def test_deactivate_perdido_ramo_antigo_acaba_por_calar(self):
        for extra in (False, True):
            with self.subTest(extra=extra):
                s, t = sim(extra, perde_tipo=(wire.T_DEACTIVATE,))
                s.start_all(spread=0.1)
                s.run(20.0)
                for l in t.links:                       # O2-O7 fica lento: O6 passa a usar O5
                    if {l["a"], l["b"]} == {"O2", "O7"}:
                        l["delay_ms"] = 300
                s.run(80.0)
                self.assertEqual(s.logic["O6"].rotas["video1"].origem, "O5")
                self.assertEqual(dados_enviados(s, "O7", "O6", 70.0, 80.0), [],
                                 "o ramo antigo continua a enviar dados")

    def test_activate_perdido_o_cliente_acaba_por_receber(self):
        for extra in (False, True):
            with self.subTest(extra=extra):
                s, _ = sim(extra)
                perdidos = {"n": 0}
                original = s._send

                def _send(de, dst, data, _o=original):
                    if data[1] == wire.T_ACTIVATE and perdidos["n"] < 2:
                        perdidos["n"] += 1             # os dois primeiros ACTIVATE perdem-se
                        return
                    return _o(de, dst, data)
                s._send = _send
                s.start_all(spread=0.1)
                s.run(40.0)
                dados = [x[0] for x in s.logs if x[1] == "C3" and x[2].startswith("DATA [")]
                self.assertTrue(dados, "o C3 nunca recebeu video")
                self.assertLess(dados[0], 15.0)


if __name__ == "__main__":
    unittest.main()
