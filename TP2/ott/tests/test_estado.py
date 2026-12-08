"""Estado dos nos: tabela de rotas, arvore ativa e consulta por UDP (o que o professor vai ver na demo)."""
import asyncio
import json
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from ottlib import estado                 # noqa: E402
from ottlib.sim import Sim                # noqa: E402
from test_fig1 import topo                # noqa: E402


def corre(kill=None, ate=40.0):
    t = topo()
    t.nodes["S1"]["streams"] = ["video1"]
    t.nodes["C3"]["watch"] = ["video1"]
    t.nodes["C1"]["watch"] = ["video1"]
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True})
    s.start_all(spread=0.1)
    if kill:
        s.kill(kill, 20.0)
    s.run(ate)
    return s


def estados(s):
    return {n: l.estado() for n, l in s.logic.items() if hasattr(l, "estado")}


class TestEstado(unittest.TestCase):
    def test_estado_e_serializavel_e_completo(self):
        e = estados(corre())
        json.dumps(e)                                  # so tipos simples (inclui custos infinitos tratados)
        r = next(x for x in e["O6"]["rotas"] if x["fluxo"] == "video1")
        self.assertEqual(r["origem"], "O7")
        self.assertEqual(r["estado"], "ATIVA")
        self.assertEqual(r["destinos"], ["C3"])
        self.assertIn("O5", r["alternativas"])

    def test_tabela_mostra_pai_destinos_custo_e_alternativas(self):
        txt = estado.formata_tabela(estados(corre())["O6"])
        for esperado in ("pai=O7", "destinos=['C3']", "ATIVA", "alternativas: O5=", "custo="):
            self.assertIn(esperado, txt)

    def test_arvore_ativa_da_figura_1(self):
        txt = estado.formata_arvore(estados(corre()), "video1")
        linhas = [l.rstrip() for l in txt.splitlines()]
        self.assertEqual(linhas[1], "S1")
        # S1 > O2 > {O3 > C1, O7 > O6 > C3}
        pos = {n: next(i for i, l in enumerate(linhas) if l.lstrip("|` -").startswith(n + " ") or l.lstrip("|` -") == n)
               for n in ("S1", "O2", "O3", "C1", "O7", "O6", "C3")}
        self.assertLess(pos["S1"], pos["O2"])
        self.assertLess(pos["O2"], pos["O3"])
        self.assertLess(pos["O3"], pos["C1"])
        self.assertLess(pos["O7"], pos["O6"])
        self.assertLess(pos["O6"], pos["C3"])
        self.assertIn("(CLIENTE)", linhas[pos["C3"]])
        self.assertNotIn("(!)", txt)                   # filhos e pais concordam
        self.assertNotIn("O5", "\n".join(linhas[:pos["C3"] + 1]).replace("O5<-", ""))   # O5 fora da arvore ativa

    def test_arvore_muda_depois_de_matar_o_o7(self):
        txt = estado.formata_arvore(estados(corre(kill="O7")), "video1", faltam=["O7"])
        self.assertIn("O5", txt)
        linhas = txt.splitlines()
        i5 = next(i for i, l in enumerate(linhas) if l.lstrip("|` -").startswith("O5 "))
        i6 = next(i for i, l in enumerate(linhas) if l.lstrip("|` -").startswith("O6 "))
        self.assertLess(i5, i6)                        # agora O5 > O6 > C3
        self.assertIn("sem resposta: O7", txt)

    def test_consulta_udp_de_ida_e_volta(self):
        class Falso:
            def estado(self):
                return {"no": "X", "estado": "JOINED", "vizinhos": [], "rotas": []}

        async def corre_consulta():
            loop = asyncio.get_running_loop()
            tr, _ = await loop.create_datagram_endpoint(lambda: estado.Servidor(Falso()),
                                                        local_addr=("127.0.0.1", 0))
            porta = tr.get_extra_info("sockname")[1]
            try:
                return await estado.consulta({"X": ("127.0.0.1", porta), "Y": ("127.0.0.2", porta)}, timeout=0.4)
            finally:
                tr.close()
        ok, faltam = asyncio.run(corre_consulta())
        self.assertEqual(ok["X"]["no"], "X")
        self.assertEqual(faltam, ["Y"])


if __name__ == "__main__":
    unittest.main()
