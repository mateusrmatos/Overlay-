"""ABR (adaptacao HD <-> SD, extra E6): o cliente passa de HD para SD quando a perda sobe e volta a HD quando estabiliza.

Cenario: Figura 1 densa, S1 serve duas qualidades ("hd" e "sd") e o C1 ativa o ABR (como o comando `abr hd sd` da consola).
Mede-se na simulacao (tempo virtual, 10 DATA/s): sem perda nunca troca; com 15 % de perda na ligacao do pai do C1 desce
para SD em poucos segundos; quando a perda acaba e o SD fica estavel, sobe de novo para HD ao fim da espera inicial (15 s).
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from ottlib.sim import Sim                                # noqa: E402
from ottlib.topology import Topology                      # noqa: E402

T_PERDA, T_FIM_PERDA, FIM = 40.0, 75.0, 130.0


def corre(com_perda):
    t = Topology.load(os.path.join(RAIZ, "cenarios", "fig1_denso.json"))
    t.nodes["S1"]["streams"] = ["hd", "sd"]
    s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "rejoin": True})
    s.start_all(spread=0.1)
    s.run(15.0)
    acts = []
    s.logic["C1"].configurar_abr(acts, "hd", "sd")
    s._exec("C1", acts)
    s.run(T_PERDA)
    if com_perda:
        pai = s.logic["C1"].rotas["hd"].origem
        l = t.link_between(pai, "C1")
        l["loss"] = 0.15
        s.run(T_FIM_PERDA)
        l["loss"] = 0.0
    s.run(FIM)
    return [(tt, x) for tt, d, x in s.logs if d == "C1" and x.startswith("ABR [")]


class TestABR(unittest.TestCase):
    def test_sem_perda_nunca_troca_de_qualidade(self):
        self.assertEqual(corre(False), [])

    def test_desce_para_sd_com_perda_e_sobe_para_hd_quando_estabiliza(self):
        trocas = corre(True)
        self.assertEqual(len(trocas), 2, trocas)
        (t1, x1), (t2, x2) = trocas
        self.assertIn("hd -> sd", x1)
        self.assertIn("perda", x1)
        # a perda e medida em janelas de 2 s sobre amostras aleatorias: com 15 % reage na 1.a janela (1,3 s) ou, com
        # menos sorte, na 2.a ou 3.a (3,3 / 5,3 s). Em 12 sementes: 1,3 s a 7,3 s, mediana 3,3 s. Aqui: no maximo 8 s.
        self.assertLess(t1 - T_PERDA, 8.0)
        self.assertIn("sd -> hd", x2)
        # espera inicial de 15 s em SD estavel. Pode ate subir antes de a perda acabar se, entretanto, o C1 mudar de
        # pai para um caminho sem perda (a metrica penaliza a perda): o que conta e o SD ter estado estavel 15 s.
        self.assertGreaterEqual(t2 - t1, 15.0)
        self.assertLess(t2 - T_FIM_PERDA, 25.0)


if __name__ == "__main__":
    unittest.main()
