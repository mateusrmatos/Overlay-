"""Extra: morte catastrofica -> o no isolado volta a pedir vizinhos ao bootstrapper (uma vez).

O bootstrapper continua SEM estado: so devolve, da tabela estatica, os vizinhos dos vizinhos mortos.
Fora deste caso, depois do arranque ninguem fala com o bootstrapper.
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib import core, wire                  # noqa: E402
from ottlib.sim import Sim, BOOT               # noqa: E402
from test_fig1 import topo, CLIENTES           # noqa: E402
from test_keepalive import buraco_max          # noqa: E402


def corre(kill=None, rejoin=True, ate=90.0, kill_at=40.0):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1"]
    for c in CLIENTES:
        t.nodes[c]["watch"] = ["video1"]
        t.nodes[c]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": rejoin})
    s.start_all(spread=0.1)
    if kill:
        s.kill(kill, kill_at)
    s.run(ate)
    return s


def rejoins(s):
    return [p for p in s.trace if p[3] == wire.T_REJOIN and p[5] == "enviado" and p[2] == BOOT]


class TestMorteCatastrofica(unittest.TestCase):
    def test_so_pede_depois_de_confirmar_o_silencio(self):
        """Morte real do O7: o C2 espera REJOIN_CONFIRM s de silencio total antes de ir ao bootstrapper."""
        s = corre(kill="O7")
        pedidos = [p[0] for p in rejoins(s) if p[1] == "C2"]
        self.assertTrue(pedidos)
        self.assertGreaterEqual(pedidos[0] - 40.0, core.REJOIN_CONFIRM - 0.5)
        self.assertLess(pedidos[0] - 40.0, core.REJOIN_CONFIRM + 1.5)

    def test_clientes_isolados_recuperam(self):
        for morto, clientes in (("O7", ["C2"]), ("O5", ["C4", "C5"]), ("O6", ["C3"]), ("O3", ["C1"])):
            s = corre(kill=morto)
            for c in clientes:
                with self.subTest(morto=morto, cliente=c):
                    self.assertLess(buraco_max(s, c, 40.0), core.REJOIN_CONFIRM + 3.0)   # 10 s de confirmacao + REJOIN

    def test_sem_o_extra_ficam_isolados(self):
        s = corre(kill="O7", rejoin=False)
        self.assertEqual(buraco_max(s, "C2", 40.0), float("inf"))
        self.assertEqual(rejoins(s), [])

    def test_pede_uma_unica_vez_por_no_isolado(self):
        s = corre(kill="O5")
        quem = sorted(p[1] for p in rejoins(s))
        self.assertEqual(quem, ["C4", "C5"])          # cada cliente isolado pede uma vez

    def test_sem_falhas_ou_sem_isolamento_ninguem_pede(self):
        self.assertEqual(rejoins(corre()), [])                      # rede saudavel
        self.assertEqual(rejoins(corre(kill="O2")), [])             # ninguem fica sem vizinhos vivos com interesse

    def test_bootstrapper_em_baixo_volta_a_pedir_quando_regressa(self):
        """Mata-se o B e depois o O7: o C2 pede, ninguem responde. Quando o B volta, o C2 recupera."""
        t = topo()
        t.nodes["S1"]["streams"] = ["video1"]
        t.nodes["C2"]["watch"] = ["video1"]
        t.nodes["C2"]["no_transit"] = True
        s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
        s.start_all(spread=0.1)
        s.kill(BOOT, 30.0)
        s.kill("O7", 40.0)
        s.restart(BOOT, 70.0)
        s.run(110.0)
        dados = [x[0] for x in s.logs if x[1] == "C2" and x[2].startswith("DATA [")]
        self.assertFalse(any(41 < x < 70 for x in dados))          # sem B nao ha como recuperar
        self.assertTrue(any(x > 100 for x in dados))               # com o B de volta, recupera
        self.assertLessEqual(len([p for p in rejoins(s) if p[1] == "C2"]), 12)   # nao inunda o B

    def test_depois_do_arranque_so_REJOIN_vai_ao_bootstrapper(self):
        s = corre(kill="O7")
        tipos = {p[3] for p in s.trace if p[2] == BOOT and p[0] > 20.0 and p[5] == "enviado"}
        self.assertEqual(tipos, {wire.T_REJOIN})

    def test_bootstrapper_sem_estado_e_escolhe_vizinhos_dos_mortos(self):
        b = core.Bootstrapper(topo().tabela_vizinhos() if hasattr(topo(), "tabela_vizinhos") else {})
        a = b._sugere("C1", ["O3"])
        self.assertEqual(sorted(n for n, _, _ in a), ["O2", "O5"])
        self.assertEqual(a, b._sugere("C1", ["O3"]))               # mesma resposta, nada guardado
        for n, _, _ in b._sugere("C3", ["O6"]):
            self.assertNotIn(n, ("C3", "O6"))                      # nunca o proprio nem os mortos
            self.assertGreaterEqual(len(b.tabela[n]), 2)           # nunca folhas

    def test_mensagem_rejoin_ida_e_volta_e_invalida(self):
        data = wire.enc_rejoin(7, "C1", ["O3", "O5"])
        tipo, mid, pl = wire.decode(data)
        self.assertEqual((tipo, mid), (wire.T_REJOIN, 7))
        self.assertEqual(wire.dec_rejoin(pl), ("C1", ["O3", "O5"]))
        for lixo in (b"", b"\x02C1", b"\x02C1\x05\x02O3", pl + b"x"):
            with self.assertRaises(wire.WireError):
                wire.dec_rejoin(lixo)


if __name__ == "__main__":
    unittest.main()
