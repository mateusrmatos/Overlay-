"""Correcoes da revisao (pontos do ficheiro 'pontos a rever'):
 1. o bootstrapper nao sugere CLIENTES (--no-transit) como vizinhos num REJOIN (papel vem da configuracao estatica);
 2. a condicao DUAL de _expirar_rotas usa a distancia viavel (fd), como _failover_rota;
 3. um no --no-transit anuncia as suas rotas LOCAIS a um vizinho que regressa (e continua sem anunciar as alheias).
"""
import json
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

from ottlib import core, wire                              # noqa: E402
from ottlib.importar import importar, le_arestas           # noqa: E402
from ottlib.sim import Sim                                 # noqa: E402
from ottlib.topology import Topology                       # noqa: E402
from test_fig1_denso import SERVE, WATCH                   # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
CLIENTES = {"C1", "C2", "C3", "C4", "C5"}


def tab(nome):
    t = Topology.load(os.path.join(CEN, nome + ".json"))
    return t, core.Bootstrapper(t.tabela_vizinhos(), no_transit=t.sem_transito())


class TestSugereSemClientes(unittest.TestCase):
    def test_importador_marca_so_os_clientes(self):
        for nome in ("fig1", "fig1_denso", "fig1_denso3"):
            t, _ = tab(nome)
            self.assertEqual(t.sem_transito(), CLIENTES, nome)
        t, _ = tab("cenario1_core")
        self.assertEqual(t.sem_transito(), {"C1", "C2"})
        t, _ = tab("cenario2_core")
        self.assertEqual(t.sem_transito(), {"C1", "C2"})

    def test_json_e_importador_concordam(self):
        for nome, ov, su in (("fig1", "fig1_overlay.txt", False), ("fig1_denso", "fig1_denso_overlay.txt", False),
                             ("fig1_denso3", "fig1_denso3_overlay.txt", False),
                             ("cenario1_core", "cenario1_overlay.txt", True),
                             ("cenario2_core", "cenario2_overlay.txt", True)):
            with open(os.path.join(CEN, nome + ".json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f), importar(os.path.join(CEN, "cenario3_core.xml"),
                                                        le_arestas(os.path.join(CEN, ov)), so_usados=su), nome)

    def test_denso_e_denso3_nunca_sugerem_clientes(self):
        for nome in ("fig1_denso", "fig1_denso3"):
            t, b = tab(nome)
            for no in t.nodes:
                viz = [n for n, _, _ in t.tabela_vizinhos()[no]]
                for mortos in (viz, viz[:1], viz[:2]):
                    for n, _, _ in b._sugere(no, mortos):
                        self.assertNotIn(n, CLIENTES, (nome, no, mortos))

    def test_sem_a_configuracao_o_comportamento_antigo_mantem_se(self):
        """Sem no_transit na construcao (como antes): so filtra folhas; no denso ainda sugeriria clientes."""
        t = Topology.load(os.path.join(CEN, "fig1_denso.json"))
        b = core.Bootstrapper(t.tabela_vizinhos())
        self.assertTrue({n for n, _, _ in b._sugere("O2", ["O3", "O7"])} & CLIENTES)

    def test_os_nos_de_transito_continuam_a_ser_sugeridos(self):
        _, b = tab("fig1_denso")
        self.assertEqual({n for n, _, _ in b._sugere("O2", ["O3", "O7"])}, {"O5", "O6", "S2"})

    def test_rejoin_na_simulacao_nunca_recebe_clientes(self):
        """Tres mortes (O3, O6, O7) isolam o C2 em denso3: o REJOIN do C2 recebe so nos de transito (antes tambem C1, C3, C4, C5)."""
        t = Topology.load(os.path.join(CEN, "fig1_denso3.json"))
        for n, s in SERVE.items():
            t.nodes[n]["streams"] = list(s)
        for n, s in WATCH.items():
            t.nodes[n]["watch"] = list(s)
        s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
        s.start_all(spread=0.1)
        for n, at in (("O3", 60.0), ("O6", 60.0), ("O7", 60.0)):
            s.kill(n, at)
        s.run(110.0)
        respostas = [x for t_, d, x in s.logs if x.startswith("REJOIN de")]
        self.assertTrue(respostas, "devia haver pelo menos um REJOIN (partição real)")
        for linha in respostas:
            sugiro = linha.split("sugiro:", 1)[1].replace(" ", "").split(",")
            self.assertFalse(set(sugiro) & CLIENTES, linha)
        self.assertIn("sugiro: O2, O5, S1, S2", respostas[0])


def no_com_rota(**kw):
    n = core.Node("N", ("10.0.0.254", 9000), route_stale_after=6.0, **kw)
    for nome, srtt in (("A", 0.004), ("P", 0.004)):             # custo da ligacao = srtt * 500 = 2 ms
        v = core.Vizinho(nome, (f"10.0.0.{ord(nome)}", 5000))
        v.alive, v.srtt, v.last_heard = True, srtt, 0.0
        n.vizinhos[nome] = v
    return n


class TestDualNaExpiracao(unittest.TestCase):
    def _rota(self, n, anunciado):
        r = core.Rota("s", "S", "P", 4.0, 5, now=0.0)          # pai P, custo 4 -> fd = 4
        r.custo = 10.0                                         # o custo subiu: fd continua 4, custo = 10
        self.assertEqual((r.fd, r.custo), (4.0, 10.0))
        r.alternativas["A"] = (anunciado, 6, "S")              # A anuncia `anunciado`; ligacao a A custa 2 ms
        r.seq_por_srv["S"] = (6, 6.5)                          # o mesmo servidor ainda anuncia (por A)
        r.last_updated = 0.0                                   # mas P ja calou ha > 6 s
        n.rotas["s"] = r
        return r

    def test_alternativa_que_nao_cumpre_a_distancia_viavel_e_recusada(self):
        n = no_com_rota()
        r = self._rota(n, 8.0)                                 # 8 - 2 = 6: < custo (10) mas NAO < fd (4)
        n._expirar_rotas([], 7.0)
        self.assertIsNone(r.origem)                            # nao muda para A (podia ser um ciclo)

    def test_alternativa_viavel_e_aceite(self):
        n = no_com_rota()
        r = self._rota(n, 5.0)                                 # 5 - 2 = 3 < fd (4)
        n._expirar_rotas([], 7.0)
        self.assertEqual(r.origem, "A")


class TestNoTransitComRotasLocais(unittest.TestCase):
    def _adverts(self, n):
        acts = []
        v = n.vizinhos["A"]
        n._enviar_rotas_conhecidas_a(acts, v)
        out = []
        for a in acts:
            if isinstance(a, core.Send):
                tipo, _, _ = wire.decode(a.data)
                out.append(tipo)
        return out

    def test_servidor_no_transit_anuncia_as_streams_locais_a_quem_regressa(self):
        n = no_com_rota(streams=("v1",), no_transit=True)
        self.assertEqual(self._adverts(n), [wire.T_ADVERT])

    def test_cliente_no_transit_continua_sem_anunciar_rotas_alheias(self):
        n = no_com_rota(no_transit=True)
        r = core.Rota("v1", "S", "P", 3.0, 5, now=0.0)
        n.rotas["v1"] = r
        self.assertEqual(self._adverts(n), [])

    def test_no_normal_anuncia_as_rotas_conhecidas(self):
        n = no_com_rota()
        n.rotas["v1"] = core.Rota("v1", "S", "P", 3.0, 5, now=0.0)
        self.assertEqual(self._adverts(n), [wire.T_ADVERT])


class TestCenario2CorteDeLigacao(unittest.TestCase):
    """RESULTADOS_CORE (cenario 2, corte O2-O7): o O7 continua vivo e liga ao O3, por isso nao ha REJOIN."""

    def test_corte_o2_o7_recupera_pelo_o3_sem_tocar_no_bootstrapper(self):
        t = Topology.load(os.path.join(CEN, "cenario2_core.json"))
        t.nodes["S1"]["streams"] = ["video1"]
        for c in ("C1", "C2"):
            t.nodes[c]["watch"] = ["video1"]
        s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
        s.start_all(spread=0.1)
        s.run(40.0)
        l = t.link_between("O2", "O7")
        l["loss"] = 1.0
        s.run(70.0)
        l["loss"] = 0.0
        s.run(110.0)
        self.assertEqual(len([p for p in s.pacotes(para="BOOT") if p[0] > 15]), 0)
        for c, limite in (("C1", 3.0), ("C2", 0.5)):
            ts = [tt for tt, d, x in s.logs if d == c and x.startswith("DATA [video1]")]
            w = [a for a in ts if a >= 39.5] + [110.0]
            self.assertLess(max(b - a for a, b in zip(w, w[1:])), limite, c)


class TestMedir(unittest.TestCase):
    def test_no_inexistente_da_erro_claro(self):
        import medir
        with self.assertRaises(SystemExit) as c:
            medir.medir(os.path.join(CEN, "fig1.json"), [("O1", "video1")], [])
        self.assertIn("O1", str(c.exception))
        self.assertIn("S1", str(c.exception))


if __name__ == "__main__":
    unittest.main()
