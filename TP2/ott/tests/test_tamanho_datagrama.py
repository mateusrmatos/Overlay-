"""Ingestao: datagramas do FFmpeg maiores que MAX_PAYLOAD sao descartados com aviso (nao fragmentam no IP)."""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib import core, wire                              # noqa: E402


def servidor_com_cliente():
    """S1 a servir video1 por ingestao FFmpeg; a rota e ativada na mao (o teste e so do plano de dados)."""
    n = core.Node("S1", ("127.0.0.1", 9000), streams=["video1"], ingested_streams=["video1"])
    r = n.rotas["video1"]
    return n, r


class TestTamanho(unittest.TestCase):
    def test_ffmpeg_pkt_size_1316_cabe_na_mtu(self):
        # 1316 B de media + cabecalho (4) + nome (1+6) + seq (4) = 1331 B < 1472 B (MTU 1500 - IP - UDP)
        pkt = wire.enc_data(1, "video1", 1, b"\0" * 1316)
        self.assertLess(len(pkt), 1472)
        self.assertLessEqual(1316, core.MAX_PAYLOAD)

    def test_limite_deixa_margem_para_nomes_compridos(self):
        nome = "x" * 31                                          # maximo do protocolo
        pkt = wire.enc_data(1, nome, 1, b"\0" * core.MAX_PAYLOAD)
        self.assertLess(len(pkt), 1472)

    def test_datagrama_grande_e_descartado_uma_vez_com_aviso(self):
        n, r = servidor_com_cliente()
        r.destinos.add("O2")                                     # um interessado a jusante => rota ativa
        n.vizinhos["O2"] = core.Vizinho("O2", ("10.0.0.2", 5000))
        n.vizinhos["O2"].alive = True
        acts = []
        self.assertFalse(n.enviar_dados(acts, "video1", payload=b"\0" * (core.MAX_PAYLOAD + 1)))
        self.assertFalse(n.enviar_dados(acts, "video1", payload=b"\0" * 4000))
        avisos = [a for a in acts if isinstance(a, core.Log) and "descartado" in a.text]
        self.assertEqual(len(avisos), 1)                         # um aviso so, nao uma linha por pacote
        self.assertEqual(r.descartadas_tamanho, 2)
        self.assertEqual(r.frames_enviadas, 0)                   # nao consome numero de sequencia

    def test_datagrama_normal_continua_a_passar(self):
        n, r = servidor_com_cliente()
        r.destinos.add("O2")                                     # um interessado a jusante => rota ativa
        n.vizinhos["O2"] = core.Vizinho("O2", ("10.0.0.2", 5000))
        n.vizinhos["O2"].alive = True
        self.assertTrue(n.enviar_dados([], "video1", payload=b"\0" * 1316))
        self.assertEqual(r.frames_enviadas, 1)


if __name__ == "__main__":
    unittest.main()
