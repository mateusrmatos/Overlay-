"""Os tres cenarios do guiao no mesmo underlay do CORE da Figura 1 (cenarios/cenario{1,2}_core.json + fig1)
e a regra de que, sem clientes, as rotas existem mas ficam inativas e nao ha trafego de dados."""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from ottlib.sim import Sim                                # noqa: E402
from ottlib.topology import Topology                      # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
DE, ATE = 10.0, 30.0


def corre(nome_json, serve, watch, ate=ATE, mudar=None, mudar_em=None, ate2=None):
    t = Topology.load(os.path.join(CEN, nome_json))
    for n, st in serve.items():
        t.nodes[n]["streams"] = list(st)
    for n, st in watch.items():
        t.nodes[n]["watch"] = list(st)
        t.nodes[n]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    if mudar:
        s.run(mudar_em)
        mudar(t)
    s.run(ate2 or ate)
    return s


def data(s, de=None, para=None):
    return len([p for p in s.pacotes(de=de, para=para, tipo=12) if DE <= p[0] < ATE])


class TestCenario1(unittest.TestCase):
    """Servidor - no intermedio - 2 clientes (4 nos)."""

    def setUp(self):
        self.s = corre("cenario1_core.json", {"S1": ["video1"]}, {"C1": ["video1"], "C2": ["video1"]})

    def test_topologia_do_guiao(self):
        t = self.s.topo
        self.assertEqual(set(t.nodes), {"S1", "O2", "C1", "C2"})
        self.assertEqual({frozenset((l["a"], l["b"])) for l in t.links},
                         {frozenset(x) for x in (("S1", "O2"), ("O2", "C1"), ("O2", "C2"))})

    def test_os_dois_clientes_recebem(self):
        for c in ("C1", "C2"):
            self.assertGreater(self.s.logic[c].rotas["video1"].frames_recebidas, 150, c)

    def test_servidor_envia_uma_copia_e_o_intermedio_replica(self):
        self.assertEqual(data(self.s, "O2", "C1"), data(self.s, "S1"))
        self.assertEqual(data(self.s, "O2", "C2"), data(self.s, "S1"))
        self.assertEqual(len({(d, p) for _, d, p, ty, _, _ in self.s.pacotes(tipo=12) if d == "S1"}), 1)


class TestCenario2(unittest.TestCase):
    """Servidor - central - (superior, inferior ligados entre si) - 2 clientes (6 nos): caminho alternativo."""

    def test_topologia_do_guiao(self):
        t = Topology.load(os.path.join(CEN, "cenario2_core.json"))
        self.assertEqual(set(t.nodes), {"S1", "O2", "O3", "O7", "C1", "C2"})
        self.assertEqual(len(t.links), 6)
        self.assertIsNotNone(t.link_between("O3", "O7"))                    # a ligacao que da o caminho alternativo

    def test_caminho_direto_e_quebra_da_ligacao_central_inferior_recupera_pelo_alternativo(self):
        def corta(t):
            t.link_between("O2", "O7")["loss"] = 1.0                        # buraco negro entre o central e o inferior
        s = corre("cenario2_core.json", {"S1": ["video1"]}, {"C1": ["video1"], "C2": ["video1"]},
                  mudar=corta, mudar_em=30.0, ate2=60.0)
        self.assertEqual(s.logic["O7"].rotas["video1"].origem, "O3")        # passou a vir pelo superior
        self.assertEqual(s.logic["C1"].rotas["video1"].origem, "O7")
        ts = [t for t, d, x in s.logs if d == "C1" and x.startswith("DATA [video1]") and t >= 29.5] + [60.0]
        self.assertLess(max(b - a for a, b in zip(ts, ts[1:])), 5.0)         # C1 continua a receber
        self.assertEqual(len([p for p in s.pacotes(para="BOOT") if p[0] > 15]), 0)   # sem bootstrapper


class TestSemClientesSemTrafego(unittest.TestCase):
    """Guiao (Etapa 2): sem clientes as rotas existem nas tabelas mas ficam INATIVAS e nao ha trafego."""

    def test_nenhum_cenario_gera_dados_nem_ativacoes_sem_clientes(self):
        for js, serve in (("cenario1_core.json", {"S1": ["video1", "video2"]}),
                          ("cenario2_core.json", {"S1": ["video1", "video2"]}),
                          ("fig1.json", {"S1": ["video1", "video2"], "S2": ["video3", "video4"]})):
            s = corre(js, serve, {}, ate=40)
            self.assertEqual(len(s.pacotes(tipo=12)), 0, js)                 # DATA
            self.assertEqual(len(s.pacotes(tipo=8)), 0, js)                  # ACTIVATE
            self.assertGreater(len(s.pacotes(tipo=5)), 0, js)                # mas as rotas sao anunciadas
            for n in s.topo.nodes:
                for st, r in s.logic[n].rotas.items():
                    if not r.local:
                        self.assertFalse(r.ativa, f"{js}: {n} {st}")         # tabelas com rotas inativas


if __name__ == "__main__":
    unittest.main()
