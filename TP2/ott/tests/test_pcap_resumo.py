"""pcap_resumo: o buraco de um cliente e medido por (destino, stream), mesmo quando o failover muda a origem."""
import os
import struct
import subprocess
import sys
import tempfile
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from ottlib import wire                                    # noqa: E402

CEN = os.path.join(RAIZ, "cenarios", "fig1_denso.json")
IP = {"O7": "10.0.23.20", "O6": "10.0.22.20", "C3": "10.0.16.21"}


def ip_udp(src, dst, payload, porta=5000):
    udp = struct.pack("!HHHH", porta, porta, 8 + len(payload), 0) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                     bytes(map(int, src.split("."))), bytes(map(int, dst.split("."))))
    return ip + udp


def escreve_pcap(caminho, pacotes):
    """link-type RAW (101): cada pacote ja e IP."""
    with open(caminho, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101))
        for t, dados in pacotes:
            f.write(struct.pack("<IIII", int(t), int((t % 1) * 1e6), len(dados), len(dados)) + dados)


def corre_resumo(pcap, *args):
    return subprocess.run([sys.executable, os.path.join(RAIZ, "pcap_resumo.py"), pcap, "--topology", CEN, *args],
                          capture_output=True, text=True, check=True).stdout


class TestBuracoPorDestino(unittest.TestCase):
    def test_failover_O7_para_O6_aparece_como_buraco_de_2_9_s(self):
        pk, seq = [], 0
        for i in range(0, 108):                              # O7 -> C3 ate 10.7 s (10 pacotes/s)
            seq += 1
            pk.append((1000 + i * 0.1, ip_udp(IP["O7"], IP["C3"], wire.enc_data(seq, "video1", seq, b"x"))))
        for i in range(0, 30):                               # silencio ate 13.63 s; depois O6 -> C3
            seq += 1
            pk.append((1013.63 + i * 0.1, ip_udp(IP["O6"], IP["C3"], wire.enc_data(seq, "video1", seq, b"x"))))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.pcap")
            escreve_pcap(p, pk)
            sem = corre_resumo(p)
            com = corre_resumo(p, "--buracos", "1.5")
        self.assertIn("maior buraco 0.10s", sem)             # por origem, o corte nao se ve (o defeito antigo)
        self.assertRegex(sem, r"C3\s+video1\s+2\.9\ds .*origem O7 -> O6")
        self.assertRegex(com, r"2\.9\ds\s+a partir de\s+10\.\d\ds\s+C3\s+video1\s+origem O7 -> O6")


if __name__ == "__main__":
    unittest.main()
