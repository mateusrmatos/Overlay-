"""BYE: saida ordenada (comando quit). Os vizinhos reencaminham logo (sem esperar os 3 s) e, se ficarem
isolados, vao ao bootstrapper sem a espera de 10 s (a saida e certa, nao pode ser latencia). Ctrl+C = crash."""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from ottlib import core, wire                              # noqa: E402
from ottlib.importar import importar, le_arestas          # noqa: E402
from ottlib.sim import Sim                                # noqa: E402
from ottlib.topology import Topology                      # noqa: E402

CEN = os.path.join(RAIZ, "cenarios")
SERVE = {"S1": ["video1", "video2"], "S2": ["video3", "video4"]}
WATCH = {"C1": ["video1", "video3"], "C2": ["video1", "video2"], "C3": ["video1", "video4"],
         "C4": ["video2", "video3"], "C5": ["video1", "video2", "video3", "video4"]}
T0, FIM = 60.0, 90.0


def corre(denso, quem, como, restart_at=None, kill2_at=None, ate=FIM):
    nome = "fig1_denso_overlay.txt" if denso else "fig1_overlay.txt"
    t = Topology(importar(os.path.join(CEN, "cenario3_core.xml"), le_arestas(os.path.join(CEN, nome))))
    for n, s in SERVE.items():
        t.nodes[n]["streams"] = list(s)
    for n, s in WATCH.items():
        t.nodes[n]["watch"] = list(s)
        t.nodes[n]["no_transit"] = True
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    getattr(s, como)(quem, T0)
    if restart_at:
        s.restart(quem, restart_at)
    if kill2_at:
        s.kill(quem, kill2_at)
    s.run(ate)
    return s


def pior_buraco(s, clientes=WATCH, desde=T0, fim=FIM):
    pior = 0.0
    for c, streams in clientes.items():
        for st in streams:
            ts = [t for t, d, x in s.logs if d == c and x.startswith(f"DATA [{st}]")]
            w = [t for t in ts if t >= desde - 0.5] + [fim]
            pior = max(pior, max(b - a for a, b in zip(w, w[1:])))
    return pior


def pedidos_ao_boot(s):
    return [p for p in s.pacotes(para="BOOT") if p[0] > T0]


class TestBye(unittest.TestCase):
    def test_bye_existe_no_protocolo(self):
        pkt = wire.enc_name_msg(wire.T_BYE, 7, "O7")
        tipo, mid, corpo = wire.decode(pkt)
        self.assertEqual((tipo, mid, wire.dec_name_msg(corpo)), (wire.T_BYE, 7, "O7"))
        self.assertEqual(wire.nome_do_tipo(wire.T_BYE), "BYE")

    def test_quit_avisa_todos_os_vizinhos_vivos_e_ctrl_c_nao(self):
        saida = corre(True, "O7", "leave", ate=62)
        bye = {p for _, d, p, ty, _, _ in saida.pacotes(de="O7", tipo=wire.T_BYE)}
        self.assertEqual(bye, {"O2", "O5", "O6", "C2", "S2", "C3", "C5"})       # os 7 vizinhos do O7
        crash = corre(True, "O7", "kill", ate=62)
        self.assertEqual(len(crash.pacotes(tipo=wire.T_BYE)), 0)                # Ctrl+C = crash, sem aviso

    def test_vizinhos_reencaminham_logo_sem_esperar_os_3_s(self):
        s = corre(True, "O7", "leave", ate=64)
        caiu = [(t, d) for t, d, x in s.logs if "avisou que vai sair" in x]
        self.assertTrue(caiu)
        self.assertTrue(all(T0 <= t < T0 + 0.5 for t, _ in caiu), caiu)         # em milissegundos
        self.assertFalse([1 for t, d, x in s.logs if "CAIU" in x and t > T0])    # ninguem esperou o CAIU

    def test_saida_ordenada_corta_menos_que_crash_no_cenario_denso(self):
        bye, crash = corre(True, "O7", "leave"), corre(True, "O7", "kill")
        self.assertEqual(len(pedidos_ao_boot(bye)), 0)
        self.assertLess(pior_buraco(bye), pior_buraco(crash))
        self.assertLess(pior_buraco(bye), 2.5)

    def test_bye_forjado_ou_com_nome_trocado_e_ignorado(self):
        n = core.Node("O3", ("10.0.20.21", 9000))
        n.vizinhos["O2"] = core.Vizinho("O2", ("10.0.24.20", 5000))
        n.vizinhos["O2"].alive = True
        # de um endereco que nao e vizinho
        acts = n.on_packet(1.0, ("6.6.6.6", 5000), wire.enc_name_msg(wire.T_BYE, 1, "O2"))
        self.assertTrue(n.vizinhos["O2"].alive)
        # do endereco certo mas a dizer que e outro
        acts = n.on_packet(1.0, ("10.0.24.20", 5000), wire.enc_name_msg(wire.T_BYE, 2, "O7"))
        self.assertTrue(n.vizinhos["O2"].alive)
        self.assertFalse([a for a in acts if isinstance(a, core.Log) and "avisou" in a.text])


class TestSilencioDepoisDoBye(unittest.TestCase):
    """Depois de se despedir, o no fica calado: um HELLO tardio faria o vizinho dar-no como vivo outra vez."""

    def _no_com_vizinho(self):
        n = core.Node("O7", ("10.0.20.21", 9000))
        v = core.Vizinho("O6", ("10.0.22.20", 5000))
        v.alive, v.last_heard = True, 1.0
        n.vizinhos["O6"] = v
        return n

    def test_apos_despedir_os_temporizadores_nao_enviam_nada(self):
        n = self._no_com_vizinho()
        n.despedir(2.0)
        for chave in (("tick",), ("advert",), ("data",), ("rtx", 1)):
            enviados = [a for a in n.on_timer(2.1, chave) if isinstance(a, core.Send)]
            self.assertEqual(enviados, [], chave)

    def test_apos_despedir_nao_responde_a_ninguem(self):
        n = self._no_com_vizinho()
        n.despedir(2.0)
        hello = wire.enc_name_msg(wire.T_HELLO, 9, "O6")
        enviados = [a for a in n.on_packet(2.1, ("10.0.22.20", 5000), hello) if isinstance(a, core.Send)]
        self.assertEqual(enviados, [])                         # nem o ACK

    def test_antes_de_despedir_continua_normal(self):
        n = self._no_com_vizinho()
        hello = wire.enc_name_msg(wire.T_HELLO, 9, "O6")
        enviados = [a for a in n.on_packet(2.1, ("10.0.22.20", 5000), hello) if isinstance(a, core.Send)]
        self.assertTrue(enviados)                              # responde com ACK


class TestByeEIsolamento(unittest.TestCase):
    """No cenario base o C2 so tem o O7: quando este sai de proposito, o C2 pede vizinhos logo."""

    def test_isolado_apos_bye_vai_ao_bootstrapper_sem_esperar_10_s(self):
        s = corre(False, "O7", "leave")
        rejoin = [p[0] for p in pedidos_ao_boot(s) if p[1] == "C2"]
        self.assertTrue(rejoin)
        self.assertLess(rejoin[0] - T0, 1.0)                                       # imediato
        crash = corre(False, "O7", "kill")
        rj = [p[0] for p in pedidos_ao_boot(crash) if p[1] == "C2"]
        self.assertGreater(rj[0] - T0, core.REJOIN_CONFIRM - 0.5)                  # crash: espera os 10 s
        self.assertLess(pior_buraco(s, {"C2": WATCH["C2"]}), pior_buraco(crash, {"C2": WATCH["C2"]}) - 5.0)

    def test_bye_antigo_nao_dispensa_a_confirmacao_num_crash_posterior(self):
        """Um vizinho que se despediu, voltou e depois MORRE de crash: o BYE antigo nao pode contar."""
        n = core.Node("C2", ("10.0.20.21", 9000))
        v = core.Vizinho("O7", ("10.0.23.20", 5000))
        n.vizinhos["O7"] = v
        v.alive, v.last_heard = True, 1.0
        n._vizinho_caiu([], 2.0, v, bye=True)                  # saiu de proposito
        self.assertTrue(v.bye)
        v.alive, v.last_heard = True, 5.0                      # voltou
        n._vizinho_caiu([], 8.0, v)                            # agora caiu por silencio (crash)
        self.assertFalse(v.bye)


if __name__ == "__main__":
    unittest.main()
