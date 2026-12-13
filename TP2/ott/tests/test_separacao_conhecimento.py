"""Auditoria: NINGUEM no protocolo conhece (nem usa) a arvore de distribuicao.

 - Cada no so conhece os seus vizinhos e, por stream, UM pai (origem), os seus filhos (destinos) e as alternativas
   (vizinhos). Nenhuma mensagem leva caminhos/listas de nos de transito.
 - O bootstrapper nao guarda estado nenhum (so le a tabela estatica "nome -> vizinhos" do ficheiro de configuracao) e
   depois do arranque so recebe REJOIN.
 - A arvore que o `ott.py arvore` desenha e so VISUALIZACAO: vive noutro programa, noutra porta (overlay+100), le o
   estado local de cada no e nunca volta a nenhum no. Chama-la nao altera o comportamento da rede.
"""
import ast
import copy
import inspect
import os
import pickle
import subprocess
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from ottlib import core, wire                              # noqa: E402
from ottlib.sim import Sim, BOOT                           # noqa: E402
from ottlib.topology import Topology                       # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
SERVE = {"S1": ["video1", "video2"], "S2": ["video3", "video4"]}
WATCH = {"C1": ["video1", "video3"], "C2": ["video1", "video2"], "C3": ["video1", "video4"],
         "C4": ["video2", "video3"], "C5": ["video1", "video2", "video3", "video4"]}


def monta(nome_json="fig1.json", cls=Sim):
    t = Topology.load(os.path.join(CEN, nome_json))
    for n, st in SERVE.items():
        t.nodes[n]["streams"] = list(st)
    for n, st in WATCH.items():
        t.nodes[n]["watch"] = list(st)
        t.nodes[n]["no_transit"] = True
    return cls(t, seed=7, node_opts={"data_interval": 0.2, "keepalive_dados": True})


class SimGrava(Sim):
    """Sim que guarda os bytes de cada datagrama (origem, destino, instante, bytes)."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.crus = []

    def _send(self, de, dst, data):
        para = self.topo.owner.get(dst[0])
        self.crus.append((self.now, de, para, bytes(data)))
        super()._send(de, dst, data)


def imports_de(ficheiro):
    with open(os.path.join(RAIZ, "ottlib", ficheiro), encoding="utf-8") as f:
        arv = ast.parse(f.read())
    out = set()
    for n in ast.walk(arv):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            out.add(("." * n.level) + (n.module or "") + ("|" + ",".join(a.name for a in n.names) if n.level else ""))
    return out


class TestCodigoDosNos(unittest.TestCase):
    """O codigo que corre em cada no nao tem como ver a topologia nem a arvore."""

    def test_core_so_importa_collections_e_wire(self):
        self.assertEqual(imports_de("core.py"), {"collections", ".|wire"})

    def test_wire_nao_importa_nada_do_projeto(self):
        proibidos = {"estado", "topology", "core", "sim", "runtime"}
        for i in imports_de("wire.py"):
            self.assertNotIn(i.strip("."), proibidos)

    def test_no_nao_recebe_topologia_nem_tabela(self):
        params = set(inspect.signature(core.Node.__init__).parameters)
        for p in params:
            for proibido in ("topo", "tabela", "overlay", "arvore", "grafo"):
                self.assertNotIn(proibido, p.lower())

    def test_comando_node_nao_aceita_topologia(self):
        r = subprocess.run([sys.executable, os.path.join(RAIZ, "ott.py"), "node", "--name", "X",
                            "--boot", "1.2.3.4:9000", "--topology", "cenarios/fig1.json"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2)
        self.assertIn("unrecognized arguments", r.stderr)

    def test_cmd_node_nao_le_topologia(self):
        import importlib
        ott = importlib.import_module("ott")
        self.assertNotIn("Topology", inspect.getsource(ott.cmd_node))

    def test_estado_so_e_usado_pelo_runtime_para_observar(self):
        with open(os.path.join(RAIZ, "ottlib", "core.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("estado.", src)          # o core nunca chama o modulo de visualizacao
        self.assertNotIn("Topology", src)


class TestMensagens(unittest.TestCase):
    """Nenhum datagrama leva caminhos, arvores ou listas de nos de transito."""

    @classmethod
    def setUpClass(cls):
        cls.s = monta(cls=SimGrava)
        cls.s.start_all(spread=0.3)
        cls.s.kill("O5", 20)                 # no base: provoca REJOIN (morte catastrofica) de C4/C5
        cls.s.run(60)

    def test_todos_os_datagramas_reconstroem_se_dos_seus_campos(self):
        """Descodificar e voltar a codificar da os mesmos bytes => nao ha nenhum campo escondido (ex.: um caminho)."""
        vistos = set()
        for t, de, para, data in self.s.crus:
            tipo, mid, payload = wire.decode(data)
            vistos.add(tipo)
            if tipo in (wire.T_REGISTER, wire.T_HELLO, wire.T_BYE):
                nome = wire.dec_name_msg(payload)
                self.assertEqual(wire.enc_name_msg(tipo, mid, nome), data)
            elif tipo == wire.T_ADVERT:
                campos = wire.dec_advert(payload)
                self.assertEqual(len(campos), 4)              # stream, servidor, seq, custo: nao ha caminho
                self.assertEqual(wire.enc_advert(mid, *campos), data)
            elif tipo in (wire.T_ACTIVATE, wire.T_DEACTIVATE):
                self.assertEqual(wire.enc_stream_msg(tipo, mid, wire.dec_stream_msg(payload)), data)
            elif tipo == wire.T_DATA:
                self.assertEqual(wire.enc_data(mid, *wire.dec_data(payload)), data)
            elif tipo == wire.T_ACK:
                self.assertEqual(len(data), 4)
            elif tipo == wire.T_NEIGHBOURS:
                self.assertEqual(de, BOOT)                   # so o bootstrapper envia listas de vizinhos
                self.assertEqual(wire.enc_neighbours(mid, wire.dec_neighbours(payload)), data)
            elif tipo == wire.T_REJOIN:
                self.assertEqual(para, BOOT)
                nome, mortos = wire.dec_rejoin(payload)
                self.assertEqual(wire.enc_rejoin(mid, nome, mortos), data)
            else:
                self.fail(f"tipo de mensagem inesperado na rede: {wire.nome_do_tipo(tipo)}")
        self.assertTrue({wire.T_ADVERT, wire.T_ACTIVATE, wire.T_DATA, wire.T_REJOIN} <= vistos)

    def test_o_bootstrapper_so_ve_register_e_rejoin(self):
        for t, de, para, data in self.s.crus:
            if para == BOOT:
                self.assertIn(data[1], (wire.T_REGISTER, wire.T_REJOIN))
            if de == BOOT:
                self.assertEqual(data[1], wire.T_NEIGHBOURS)

    def test_depois_do_arranque_o_bootstrapper_so_ve_rejoin(self):
        tardios = [(t, de, para, wire.nome_do_tipo(d[1])) for t, de, para, d in self.s.crus
                   if t > 12 and (para == BOOT or de == BOOT) and d[1] not in (wire.T_REJOIN, wire.T_NEIGHBOURS)]
        self.assertEqual(tardios, [])

    def test_o_rejoin_so_diz_quem_sou_e_quem_morreu(self):
        for t, de, para, data in self.s.crus:
            if data[1] == wire.T_REJOIN:
                nome, mortos = wire.dec_rejoin(wire.decode(data)[2])
                self.assertEqual(nome, de)
                self.assertTrue(set(mortos) <= self._vizinhos(nome))

    def _vizinhos(self, nome):
        return {n for n, _, _ in self.s.topo.tabela_vizinhos()[nome]}


class TestBootstrapper(unittest.TestCase):
    def setUp(self):
        self.tab = Topology.load(os.path.join(CEN, "fig1.json")).tabela_vizinhos()
        self.b = core.Bootstrapper(self.tab)

    def test_tabela_so_tem_nome_ip_porta_de_vizinhos(self):
        for nome, lista in self.tab.items():
            for entrada in lista:
                self.assertEqual(len(entrada), 3)
                self.assertIsInstance(entrada[0], str)

    def test_so_tem_configuracao_estatica(self):
        # tabela de vizinhos + papeis (quais nos sao de ponta/clientes): ambos vem do ficheiro de configuracao e
        # nunca mudam; o segundo e imutavel (frozenset). Nada de rotas, streams, arvore ou nos vivos.
        self.assertEqual(set(vars(self.b)), {"tabela", "no_transit"})
        self.assertIsInstance(self.b.no_transit, frozenset)
        cfg = Topology.load(os.path.join(CEN, "fig1.json"))
        self.assertEqual(core.Bootstrapper(cfg.tabela_vizinhos(), no_transit=cfg.sem_transito()).no_transit,
                         frozenset({"C1", "C2", "C3", "C4", "C5"}))

    def test_nada_do_que_recebe_fica_guardado(self):
        antes = pickle.dumps(vars(self.b))
        src = ("10.0.18.20", 5000)
        pacotes = [
            wire.enc_name_msg(wire.T_REGISTER, 1, "C1"),
            wire.enc_rejoin(2, "C4", ["O5"]),
            wire.enc_advert(3, "video1", "S1", 5, 12.5),
            wire.enc_stream_msg(wire.T_ACTIVATE, 4, "video1"),
            wire.enc_data(5, "video1", 9, b"xx"),
            wire.enc_name_msg(wire.T_HELLO, 6, "O3"),
            b"\x01",
        ]
        for i, p in enumerate(pacotes):
            self.b.on_packet(10.0 + i, src, p)
        self.assertEqual(pickle.dumps(vars(self.b)), antes)

    def test_so_responde_a_register_e_rejoin(self):
        for p in (wire.enc_advert(3, "video1", "S1", 5, 12.5), wire.enc_stream_msg(wire.T_ACTIVATE, 4, "video1"),
                  wire.enc_data(5, "video1", 9, b"xx")):
            acts = self.b.on_packet(1.0, ("10.0.0.1", 5000), p)
            self.assertEqual([a for a in acts if isinstance(a, core.Send)], [])

    def test_o_no_nunca_contacta_o_b_depois_do_arranque_a_nao_ser_rejoin(self):
        n = core.Node("O3", ("10.0.20.21", 9000))
        n.state = core.JOINED
        with self.assertRaises(AssertionError):
            n._send([], ("10.0.20.21", 9000), wire.enc_advert(1, "v", "S1", 1, 1.0))
        n._send([], ("10.0.20.21", 9000), wire.enc_rejoin(1, "O3", ["O2"]))      # unica excecao


class TestArvoreEVisualizacao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = monta()
        cls.s.start_all(spread=0.3)
        cls.s.run(40)

    def test_cada_no_so_conhece_vizinhos(self):
        """Pai, filhos e alternativas de cada rota sao sempre VIZINHOS DIRETOS (ou o proprio no)."""
        for nome, no in self.s.logic.items():
            if nome == BOOT:
                continue
            est = no.estado()
            viz = {v["nome"] for v in est["vizinhos"]}
            for r in est["rotas"]:
                if r["origem"]:
                    self.assertIn(r["origem"], viz, f"{nome}: pai que nao e vizinho")
                for d in r["destinos"]:
                    self.assertTrue(d in viz or d == nome or d == "LOCAL", f"{nome}: destino {d} nao e vizinho")
                for a in r["alternativas"]:
                    self.assertIn(a, viz, f"{nome}: alternativa que nao e vizinha")

    def test_estado_so_le_nao_altera_o_no(self):
        for nome, no in self.s.logic.items():
            if nome == BOOT:
                continue
            antes = pickle.dumps(vars(no))
            for _ in range(3):
                no.estado()
            self.assertEqual(pickle.dumps(vars(no)), antes, f"{nome}: estado() alterou o no")

    def test_consultar_o_estado_nao_muda_o_comportamento_da_rede(self):
        """Duas simulacoes iguais; numa 'olha-se' para todos os nos a cada 2 s (como o `arvore`). Traces identicos."""
        a = monta()
        a.start_all(spread=0.3)
        a.run(40)
        b = monta()
        b.start_all(spread=0.3)
        for t in range(2, 41, 2):
            b.run(float(t))
            for nome, no in b.logic.items():
                if nome != BOOT:
                    no.estado()
        self.assertEqual(a.trace, b.trace)


if __name__ == "__main__":
    unittest.main()
