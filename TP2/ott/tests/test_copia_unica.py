"""Replicacao em arvore: o servidor emite UMA copia de cada pacote, seja qual for o numero de clientes;
a replicacao acontece nos nos onde o caminho se divide (um pacote por ligacao da arvore)."""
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
CLIENTES = ["C1", "C2", "C3", "C4", "C5"]
DE, ATE = 20.0, 40.0                                      # janela de medida (s)


def corre(watchers):
    t = Topology(importar(os.path.join(CEN, "cenario3_core.xml"), le_arestas(os.path.join(CEN, "fig1_overlay.txt"))))
    t.nodes["S1"]["streams"] = ["video1"]
    for c in watchers:
        t.nodes[c]["watch"] = ["video1"]
        t.nodes[c]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    s.run(ATE)
    return s


def data(s, de=None, para=None):
    return len([p for p in s.pacotes(de=de, para=para, tipo=12) if DE <= p[0] < ATE])


def saltos_ate_ao_servidor(s, cliente):
    n, saltos = cliente, 0
    while n != "S1":
        n, saltos = s.logic[n].rotas["video1"].origem, saltos + 1
    return saltos


class TestCopiaUnica(unittest.TestCase):
    def test_servidor_emite_o_mesmo_com_1_ou_5_clientes(self):
        um, cinco = corre(["C1"]), corre(CLIENTES)
        self.assertEqual(data(um, "S1"), data(cinco, "S1"))     # uma copia, nao uma por cliente
        self.assertGreater(data(cinco, "S1"), 150)

    def test_replica_so_onde_o_caminho_se_divide(self):
        s = corre(CLIENTES)
        self.assertEqual(data(s, "O2", "O3"), data(s, "S1"))      # O2 envia uma copia a cada ramo
        self.assertEqual(data(s, "O2", "O7"), data(s, "S1"))

    def test_total_na_rede_e_uma_copia_por_ligacao_da_arvore_e_menor_que_unicast(self):
        s = corre(CLIENTES)
        por_copia = data(s, "S1")
        ligacoes = {(d, p) for _, d, p, ty, _, _ in s.pacotes(tipo=12)}
        self.assertEqual(data(s), por_copia * len(ligacoes))      # cada ligacao da arvore leva exatamente 1 copia
        unicast = por_copia * sum(saltos_ate_ao_servidor(s, c) for c in CLIENTES)
        self.assertLess(data(s), unicast)


if __name__ == "__main__":
    unittest.main()
