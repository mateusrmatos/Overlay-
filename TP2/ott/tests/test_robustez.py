"""Robustez: um no nunca pode rebentar com datagramas invalidos (truncados, corrompidos, aleatorios).

O professor vai estressar o protocolo; uma excecao num handler mata o no.
"""
import os
import random
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib import core, wire         # noqa: E402
from ottlib.sim import Sim            # noqa: E402
from test_fig1 import topo            # noqa: E402


def no_a_correr():
    t = topo()
    t.nodes["S1"]["streams"] = ["video1"]
    t.nodes["C3"]["watch"] = ["video1"]
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    s.run(15.0)
    return s


def pacotes_validos():
    nome = "video1"
    return [
        wire.enc_name_msg(wire.T_HELLO, 7, "O7"),
        wire.enc_name_msg(wire.T_REGISTER, 8, "O7"),
        wire.enc_advert(9, nome, "S1", 5, 7.5),
        wire.enc_advert(10, nome, "S1", 65535, float("inf")),
        wire.enc_stream_msg(wire.T_ACTIVATE, 11, nome),
        wire.enc_stream_msg(wire.T_DEACTIVATE, 12, nome),
        wire.enc_data(13, nome, 4294967295, b"x" * 1300),
        wire.enc_data(14, nome, 1, b""),
        wire.encode(wire.T_ACK, 15, b""),
        wire.enc_neighbours(16, [("O7", "10.0.23.20", 5000)]),
    ]


class TestRobustez(unittest.TestCase):
    def _alimenta(self, s, dados, src_nome="O7"):
        no = s.logic["O6"]
        src = (no.vizinhos[src_nome].addr[0], 5000)
        try:
            no.on_packet(100.0, src, dados)
        except Exception as e:                      # noqa: BLE001
            self.fail(f"o no rebentou com {dados[:24]!r}... ({len(dados)} B): {type(e).__name__}: {e}")

    def test_truncados(self):
        s = no_a_correr()
        for pkt in pacotes_validos():
            for n in range(len(pkt)):
                self._alimenta(s, pkt[:n])

    def test_bytes_corrompidos(self):
        s = no_a_correr()
        rng = random.Random(1)
        for pkt in pacotes_validos():
            for _ in range(300):
                b = bytearray(pkt)
                for _ in range(rng.randint(1, 4)):
                    b[rng.randrange(len(b))] = rng.randrange(256)
                self._alimenta(s, bytes(b))

    def test_lixo_aleatorio(self):
        s = no_a_correr()
        rng = random.Random(2)
        for _ in range(3000):
            self._alimenta(s, bytes(rng.randrange(256) for _ in range(rng.randint(0, 80))))

    def test_remetente_desconhecido(self):
        s = no_a_correr()
        no = s.logic["O6"]
        for pkt in pacotes_validos():
            no.on_packet(100.0, ("203.0.113.9", 5000), pkt)       # IP que nao e vizinho

    def test_bootstrapper_com_lixo(self):
        b = core.Bootstrapper({"O6": []})
        rng = random.Random(3)
        for _ in range(2000):
            b.on_packet(0.0, ("10.0.0.1", 5000), bytes(rng.randrange(256) for _ in range(rng.randint(0, 40))))
        for pkt in pacotes_validos():
            for n in range(len(pkt)):
                b.on_packet(0.0, ("10.0.0.1", 5000), pkt[:n])

    def test_a_simulacao_continua_depois_do_lixo(self):
        s = no_a_correr()
        rng = random.Random(4)
        for _ in range(500):
            self._alimenta(s, bytes(rng.randrange(256) for _ in range(rng.randint(0, 60))))
        s.run(40.0)
        dados = [x[0] for x in s.logs if x[1] == "C3" and x[2].startswith("DATA [")]
        self.assertTrue(any(t > 35 for t in dados))


if __name__ == "__main__":
    unittest.main()
