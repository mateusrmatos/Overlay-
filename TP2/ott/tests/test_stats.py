"""Comando `stats` (cliente): recebidos / perdidos / duplicados / fora de ordem / maior intervalo, por stream.

E so VISUALIZACAO: os contadores nao entram em nenhuma decisao do protocolo, nao ha campos novos nas mensagens e nao
mostram caminhos. Prova-se com (1) contas certas, (2) o `stats` bate com o buraco medido pelos logs da simulacao,
(3) consultar/zerar o `stats` nao muda NADA na rede (traces identicos) e (4) o codigo dos contadores so aparece onde deve.
"""
import ast
import importlib
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

from ottlib import core, estado                            # noqa: E402
from ottlib.importar import importar, le_arestas           # noqa: E402
from ottlib.sim import Sim, BOOT                           # noqa: E402
from ottlib.topology import Topology                       # noqa: E402
from test_fig1_denso import SERVE, WATCH                   # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")


class TestContas(unittest.TestCase):
    def test_sequencia_perfeita(self):
        e = core.EstatDados()
        for i in range(1, 11):
            e.nota(i, i * 0.04)
        r = e.resumo("v", 0.5)
        self.assertEqual((r["recebidos"], r["perdidos"], r["duplicados"], r["fora_ordem"]), (10, 0, 0, 0))
        self.assertAlmostEqual(r["maior_intervalo"], 0.04, places=3)
        self.assertEqual(r["buracos"], [])

    def test_perdas_contam_os_numeros_em_falta(self):
        e = core.EstatDados()
        for i, s in enumerate([1, 2, 3, 7, 8]):                    # faltam 4, 5, 6
            e.nota(s, i * 0.1)
        r = e.resumo("v", 1.0)
        self.assertEqual((r["recebidos"], r["perdidos"]), (5, 3))
        self.assertAlmostEqual(r["perda_pct"], 100 * 3 / 8, places=1)

    def test_chegada_atrasada_corrige_a_perda_e_conta_fora_de_ordem(self):
        e = core.EstatDados()
        for i, s in enumerate([1, 2, 4, 3, 5]):
            e.nota(s, i * 0.1)
        r = e.resumo("v", 1.0)
        self.assertEqual((r["recebidos"], r["perdidos"], r["fora_ordem"], r["duplicados"]), (5, 0, 1, 0))

    def test_repetido_conta_duplicado_e_nao_conta_como_recebido(self):
        e = core.EstatDados()
        for i, s in enumerate([1, 2, 2, 3]):
            e.nota(s, i * 0.1)
        r = e.resumo("v", 1.0)
        self.assertEqual((r["recebidos"], r["duplicados"], r["perdidos"]), (3, 1, 0))

    def test_servidor_que_recomeca_a_numeracao_nao_vira_perda_nem_duplicado(self):
        e = core.EstatDados()
        for i in range(1, 3001):
            e.nota(i, i * 0.04)
        e.nota(1, 125.0)
        e.nota(2, 125.04)
        r = e.resumo("v", 126.0)
        self.assertEqual((r["reinicios"], r["duplicados"], r["perdidos"]), (1, 0, 0))

    def test_servidor_reiniciado_dentro_da_janela_nao_vira_duplicados(self):
        # caso visto no CORE: servidor ia no frame 380 e foi relancado (numeracao a recomecar de 0, dentro da janela de 1000)
        e = core.EstatDados()
        t = 0.0
        for seq in range(1, 381):
            e.nota(seq, t)
            t += 0.1
        t += 30.0                                   # servidor em baixo / a ser relancado
        t_volta = t
        for seq in range(0, 60):
            e.nota(seq, t)
            t += 0.1
        self.assertEqual(e.reinicios, 1)
        self.assertEqual(e.duplicados, 0)
        self.assertEqual(e.perdidos, 0)
        self.assertEqual(e.recebidos, 380 + 60)
        self.assertAlmostEqual(e.maior_intervalo, 30.1, places=1)   # o silencio ate ao 1.o pacote novo

    def test_repetidos_isolados_continuam_a_ser_duplicados(self):
        e = core.EstatDados()
        for i, seq in enumerate(range(1, 101)):
            e.nota(seq, i * 0.1)
        t = 10.0
        for seq in (50, 51, 52, 90, 91):            # poucos repetidos seguidos: nao e reinicio
            e.nota(seq, t)
            t += 0.01
        for seq in range(101, 111):
            e.nota(seq, t)
            t += 0.1
        self.assertEqual(e.duplicados, 5)
        self.assertEqual(e.reinicios, 0)
        self.assertEqual(e.recebidos, 110)

    def test_buraco_anormal_e_registado(self):
        e = core.EstatDados()
        t = 0.0
        for s in range(1, 51):
            t += 0.04
            e.nota(s, t)
        t += 1.72                                                  # falha: video parado 1,72 s
        e.nota(51, t)
        for s in range(52, 60):
            t += 0.04
            e.nota(s, t)
        r = e.resumo("v", t)
        self.assertAlmostEqual(r["maior_intervalo"], 1.72, places=2)
        self.assertEqual(len(r["buracos"]), 1)
        self.assertAlmostEqual(r["buracos"][0][1], 1.72, places=2)

    def test_reset(self):
        e = core.EstatDados()
        for s in (1, 2, 5):
            e.nota(s, s * 0.1)
        e.zera()
        r = e.resumo("v", 1.0)
        self.assertEqual((r["recebidos"], r["perdidos"], r["maior_intervalo"], r["sem_dados_ha"]), (0, 0, 0.0, None))


def monta():
    t = Topology(importar(os.path.join(CEN, "cenario3_core.xml"),
                          le_arestas(os.path.join(CEN, "fig1_denso3_overlay.txt"))))
    for n, st in SERVE.items():
        t.nodes[n]["streams"] = list(st)
    for n, st in WATCH.items():
        t.nodes[n]["watch"] = list(st)
        t.nodes[n]["no_transit"] = True
    s = Sim(t, seed=3, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
    s.start_all(spread=0.1)
    return s


class TestNaSimulacao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = monta()
        cls.s.kill("O7", 30.0)
        cls.s.run(70.0)

    def frames(self, cliente, stream):
        return [(t, int(x.split("#")[1].split()[0])) for t, d, x in self.s.logs
                if d == cliente and x.startswith(f"DATA [{stream}]")]

    def test_o_stats_bate_com_o_buraco_medido_nos_logs(self):
        for c, st in (("C3", "video1"), ("C3", "video4"), ("C5", "video2")):
            ts = [t for t, _ in self.frames(c, st)]
            esperado = max(b - a for a, b in zip(ts, ts[1:]))
            r = {x["fluxo"]: x for x in self.s.logic[c].estatisticas(self.s.now)}[st]
            self.assertAlmostEqual(r["maior_intervalo"], esperado, places=2, msg=(c, st))

    def test_recebidos_mais_perdidos_igual_ao_intervalo_de_numeros(self):
        for c, streams in WATCH.items():
            for st in streams:
                fr = [f for _, f in self.frames(c, st)]
                r = {x["fluxo"]: x for x in self.s.logic[c].estatisticas(self.s.now)}[st]
                self.assertEqual(r["recebidos"] + r["perdidos"], max(fr) - min(fr) + 1, (c, st))
                self.assertEqual(r["recebidos"], len(set(fr)), (c, st))

    def test_nenhum_player_recebe_duplicados_apos_a_morte(self):
        for c in WATCH:
            for r in self.s.logic[c].estatisticas(self.s.now):
                self.assertEqual(r["duplicados"], 0, (c, r["fluxo"]))

    def test_so_os_clientes_tem_estatisticas(self):
        for n, no in self.s.logic.items():
            if n == BOOT or no is None:
                continue
            if n in WATCH:
                self.assertEqual(len(no.estatisticas(self.s.now)), len(WATCH[n]), n)
            else:
                self.assertEqual(no.estatisticas(self.s.now), [], n)


class TestNaoMudaNadaNaRede(unittest.TestCase):
    def test_consultar_e_zerar_o_stats_nao_altera_o_comportamento(self):
        a = monta()
        a.kill("O5", 20.0)
        a.run(45.0)
        b = monta()
        b.kill("O5", 20.0)
        for t in range(2, 46, 2):
            b.run(float(t))
            for n, no in b.logic.items():
                if n != BOOT and no is not None:
                    no.estatisticas(b.now)
                    if t % 10 == 0:
                        no.zera_estatisticas()
        b.run(45.0)
        self.assertEqual(a.trace, b.trace)

    def test_os_contadores_so_sao_tocados_onde_deve(self):
        """Estatisticas so aparecem em: __init__ (cria o dict), _on_data (escreve), estatisticas e zera_estatisticas."""
        with open(os.path.join(RAIZ, "ottlib", "core.py"), encoding="utf-8") as f:
            arv = ast.parse(f.read())
        onde = set()
        for no in ast.walk(arv):
            if isinstance(no, ast.ClassDef) and no.name == "Node":
                for fn in no.body:
                    if isinstance(fn, ast.FunctionDef):
                        for x in ast.walk(fn):
                            if (isinstance(x, ast.Attribute) and x.attr == "estat") or \
                               (isinstance(x, ast.Name) and x.id == "EstatDados"):
                                onde.add(fn.name)
        self.assertEqual(onde, {"__init__", "_on_data", "estatisticas", "zera_estatisticas"})

    def test_as_mensagens_nao_mudaram(self):
        from ottlib import wire
        self.assertEqual(wire.enc_data(1, "video1", 5, b"x"), wire.encode(wire.T_DATA, 1, wire._pack_name("video1")
                                                                           + wire._DATA_SEQ.pack(5) + b"x"))


class TestComando(unittest.TestCase):
    class RtFalso:
        def __init__(self, logic):
            self.logic, self.saida = logic, []

        def say(self, t):
            self.saida.append(t)

        def now(self):
            return 10.0

    def test_comando_stats_e_reset(self):
        ott = importlib.import_module("ott")
        no = core.Node("C9", ("10.0.0.1", 9000), watch=["video1"])
        for i, s in enumerate((1, 2, 3, 6)):
            no.estat.setdefault("video1", core.EstatDados()).nota(s, i * 0.1)
        rt = self.RtFalso(no)
        ott._handle_node_cmd(rt, "stats")
        texto = "\n".join(rt.saida)
        self.assertIn("video1", texto)
        self.assertIn("recebidos=4", texto)
        self.assertIn("perdidos=2", texto)
        rt.saida.clear()
        ott._handle_node_cmd(rt, "stats reset")
        self.assertIn("a zero", "\n".join(rt.saida))
        rt.saida.clear()
        ott._handle_node_cmd(rt, "stats")
        self.assertIn("recebidos=0", "\n".join(rt.saida))

    def test_formatador_sem_dados(self):
        self.assertIn("ainda nao recebeu", estado.formata_stats("O3", []))


if __name__ == "__main__":
    unittest.main()
