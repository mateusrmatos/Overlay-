"""Estrategia 1 (.Mjpeg do livro): fragmentacao, remontagem e transporte sobre o overlay.

O `core` nao conhece frames nem JPEG (T25 audita os imports): isto vive em `ottlib/mjpeg.py`, so nas pontas.
Provas: (1) ida-e-volta byte a byte do ficheiro real, (2) perdas/desordem/duplicados nos contadores,
(3) os fragmentos cabem em MAX_PAYLOAD, (4) pela simulacao do overlay (S1 -> C1), com os fragmentos a
passarem pelas rotas, as frames chegam identicas, (5) o `core` continua sem importar este modulo.
"""
import ast
import os
import random
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

import ott                                            # noqa: E402
from ottlib import core, mjpeg                        # noqa: E402
from ottlib.sim import Sim                            # noqa: E402
from test_fig1_denso import SERVE, WATCH               # noqa: E402
from test_fig1_denso3 import topo                     # noqa: E402

FILME = os.path.join(RAIZ, "media", "movie.Mjpeg")
PORTA_PLAYER = 9999


def frames(n=None):
    out = []
    for jpg in mjpeg.le_frames(FILME):
        out.append(jpg)
        if n and len(out) >= n:
            break
    return out


class TestFragmentacao(unittest.TestCase):
    def test_ficheiro_real_tem_500_frames_jpeg(self):
        fs = frames()
        self.assertEqual(len(fs), 500)
        self.assertTrue(all(f[:2] == b"\xff\xd8" for f in fs))

    def test_max_payload_igual_ao_do_core(self):
        self.assertEqual(mjpeg.MAX_PAYLOAD, core.MAX_PAYLOAD)

    def test_todos_os_fragmentos_cabem_em_max_payload(self):
        for n, jpg in enumerate(frames(), 1):
            for f in mjpeg.fragmenta(n, jpg):
                self.assertLessEqual(len(f), core.MAX_PAYLOAD)

    def test_ida_e_volta_byte_a_byte_das_500_frames(self):
        rem = mjpeg.Remontador()
        for n, jpg in enumerate(frames(), 1):
            got = None
            for f in mjpeg.fragmenta(n, jpg):
                got = rem.adiciona(f) or got
            self.assertEqual(got, jpg, f"frame {n}")
        self.assertEqual((rem.completas, rem.incompletas, rem.saltadas), (500, 0, 0))

    def test_fragmentos_desordenados_remontam(self):
        rnd = random.Random(7)
        rem = mjpeg.Remontador()
        for n, jpg in enumerate(frames(50), 1):
            fr = mjpeg.fragmenta(n, jpg)
            rnd.shuffle(fr)
            got = None
            for f in fr:
                got = rem.adiciona(f) or got
            self.assertEqual(got, jpg)
        self.assertEqual(rem.completas, 50)

    def test_fragmento_duplicado_conta_e_nao_estraga(self):
        jpg = frames(1)[0]
        fr = mjpeg.fragmenta(1, jpg)
        rem = mjpeg.Remontador()
        rem.adiciona(fr[0])
        rem.adiciona(fr[0])
        got = None
        for f in fr[1:]:
            got = rem.adiciona(f) or got
        self.assertEqual(got, jpg)
        self.assertEqual(rem.duplicados, 1)
        rem.adiciona(fr[2])                      # frame ja entregue: ignorada
        self.assertEqual(rem.duplicados, 2)
        self.assertEqual(rem.completas, 1)

    def test_fragmento_perdido_da_frame_incompleta_e_nao_bloqueia_as_seguintes(self):
        fs = frames(5)
        rem = mjpeg.Remontador()
        entregues = []
        for n, jpg in enumerate(fs, 1):
            fr = mjpeg.fragmenta(n, jpg)
            if n == 2:
                del fr[3]                        # perde 1 fragmento da frame 2
            for f in fr:
                g = rem.adiciona(f)
                if g:
                    entregues.append(g)
        self.assertEqual(entregues, [fs[0], fs[2], fs[3], fs[4]])
        self.assertEqual((rem.completas, rem.incompletas, rem.saltadas), (4, 1, 0))

    def test_frame_totalmente_perdida_conta_como_saltada(self):
        fs = frames(4)
        rem = mjpeg.Remontador()
        for n, jpg in enumerate(fs, 1):
            if n == 3:
                continue
            for f in mjpeg.fragmenta(n, jpg):
                rem.adiciona(f)
        self.assertEqual((rem.completas, rem.saltadas, rem.incompletas), (3, 1, 0))

    def test_lixo_e_tcp_ts_nao_sao_fragmentos(self):
        rem = mjpeg.Remontador()
        for lixo in (b"", b"\x47" + bytes(187), b"MJ", b"XX" + bytes(20),
                     mjpeg.CAB.pack(b"MJ", 1, 5, 3)):      # indice >= total
            self.assertIsNone(rem.adiciona(lixo))
        self.assertEqual(rem.invalidos, 5)

    def test_servidor_que_reinicia_a_numeracao_nao_congela_o_leitor(self):
        fs = frames(10)
        rem = mjpeg.Remontador()
        for n in range(1, 201):                          # numeracao ja alta
            for f in mjpeg.fragmenta(n, fs[n % 10]):
                rem.adiciona(f)
        entregues = []
        for n, jpg in enumerate(fs, 1):                  # o servidor reiniciou: volta a 1
            for f in mjpeg.fragmenta(n, jpg):
                g = rem.adiciona(f)
                if g:
                    entregues.append(g)
        self.assertEqual(entregues, fs)
        self.assertEqual((rem.reinicios, rem.completas), (1, 210))

    def test_desordem_pequena_nao_dispara_reinicio(self):
        fs = frames(30)
        rem = mjpeg.Remontador()
        ordem = list(range(1, 31))
        ordem[10], ordem[11] = ordem[11], ordem[10]      # troca de duas frames vizinhas
        for n in ordem:
            for f in mjpeg.fragmenta(n, fs[n - 1]):
                rem.adiciona(f)
        self.assertEqual(rem.reinicios, 0)

    def test_memoria_limitada(self):
        rem = mjpeg.Remontador()
        for n in range(1, 200):                  # so o 1.o fragmento de cada frame (nunca completam)
            rem.adiciona(mjpeg.fragmenta(n, b"x" * 5000)[0])
        self.assertLessEqual(len(rem.pendentes), mjpeg.Remontador.MAX_PENDENTES)


class TestOpcaoCLI(unittest.TestCase):
    def test_parse_mjpeg(self):
        self.assertEqual(ott.parse_mjpeg("video1:media/movie.Mjpeg"), ("video1", "media/movie.Mjpeg", 20.0))
        self.assertEqual(ott.parse_mjpeg("video1:media/movie.Mjpeg:25"), ("video1", "media/movie.Mjpeg", 25.0))
        with self.assertRaises(Exception):
            ott.parse_mjpeg("video1")
        with self.assertRaises(Exception):
            ott.parse_mjpeg("video1:f.Mjpeg:0")


class SimComPlayer(Sim):
    """Igual ao Sim, mas guarda o que cada no entregaria ao player local (127.0.0.1:PORTA_PLAYER)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.player = {}

    def _send(self, de, dst, data):
        if dst == ("127.0.0.1", PORTA_PLAYER):
            self.player.setdefault(de, []).append(data)
            return
        super()._send(de, dst, data)


def monta():
    t = topo("fig1_denso3_overlay.txt")
    for n, s in SERVE.items():
        t.nodes[n]["streams"] = list(s)
    for n, s in WATCH.items():
        t.nodes[n]["watch"] = list(s)
        t.nodes[n]["no_transit"] = True
    o = {"keepalive_dados": True, "player_addr": ("127.0.0.1", PORTA_PLAYER),
         "ingested_streams": {"video1", "video2", "video3", "video4"}}
    s = SimComPlayer(t, seed=1, node_opts=o)
    s.start_all(spread=0.1)
    return s


class TestSobreOOverlay(unittest.TestCase):
    def test_frames_chegam_identicas_a_dois_clientes_pelo_overlay(self):
        s = monta()
        s.run(20.0)                                    # topologia assente, rotas ativas
        fs = frames(60)
        for n, jpg in enumerate(fs, 1):
            acts = []
            for f in mjpeg.fragmenta(n, jpg, core.MAX_PAYLOAD):
                self.assertTrue(s.logic["S1"].enviar_dados(acts, "video1", payload=f))
            s._exec("S1", acts)
            s.run(s.now + 0.05)                        # 20 fps
        s.run(s.now + 1.0)
        for cliente in ("C1", "C2", "C3", "C5"):       # os que veem video1
            rem = mjpeg.Remontador()
            got = []
            # o payload entregue ao player e so o corpo (o fragmento)
            for d in s.player.get(cliente, []):
                g = rem.adiciona(d)
                if g:
                    got.append(g)
            self.assertEqual(got, fs, cliente)
            self.assertEqual((rem.incompletas, rem.saltadas, rem.invalidos), (0, 0, 0))

    def test_core_nao_importa_o_modulo_mjpeg(self):
        with open(os.path.join(RAIZ, "ottlib", "core.py"), encoding="utf-8") as f:
            arv = ast.parse(f.read())
        mods = set()
        for no in ast.walk(arv):
            if isinstance(no, ast.Import):
                mods |= {a.name.split(".")[0] for a in no.names}
            elif isinstance(no, ast.ImportFrom):
                mods.add((no.module or "").split(".")[0])
        self.assertFalse(mods - {"collections", "wire", ""}, mods)
        with open(os.path.join(RAIZ, "ottlib", "mjpeg.py"), encoding="utf-8") as f:
            arv = ast.parse(f.read())
        mods = set()
        for no in ast.walk(arv):
            if isinstance(no, ast.Import):
                mods |= {a.name.split(".")[0] for a in no.names}
            elif isinstance(no, ast.ImportFrom):
                mods.add((no.module or "").split(".")[0])
        self.assertEqual(mods, {"struct"})


if __name__ == "__main__":
    unittest.main()
