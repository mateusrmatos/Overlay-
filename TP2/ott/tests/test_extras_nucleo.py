"""Extras do nucleo (revisao final): ADVERT com custo infinito + veneno inverso, distancia viavel (FD) que nao recomeca ao
perder a rota, margem absoluta na histerese e REJOIN alargado (vizinho vivo mas sem rota).

Tudo na SIMULACAO (tempo virtual, repetivel). Cada teste nomeia o problema que resolve:
 - ciclos de "rotas fantasma" quando um servidor fica isolado (antes: 6 s com os nos a escolherem-se uns aos outros);
 - trocas de pai por ruido de decimas de ms (CORE: custos de ~1 ms, histerese de 15 % sozinha era vencida);
 - clientes com um vizinho vivo mas sem caminho (antes: ficavam sem video para sempre, sem REJOIN).
"""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

from ottlib import core, wire                              # noqa: E402
from ottlib.sim import Sim, BOOT                           # noqa: E402
from test_ciclos import tem_ciclo, pais                    # noqa: E402
from test_fig1_denso import SERVE, WATCH                   # noqa: E402
from test_fig1_denso3 import topo                          # noqa: E402

INF = float("inf")


def no_com_rota(**kw):
    """Nó N com dois vizinhos vivos (A e P); a ligacao a cada um custa 2 ms (srtt 4 ms)."""
    n = core.Node("N", ("10.0.0.254", 9000), route_stale_after=6.0, **kw)
    for nome in ("A", "P"):
        v = core.Vizinho(nome, (f"10.0.0.{ord(nome)}", 5000))
        v.alive, v.srtt, v.last_heard = True, 0.004, 0.0
        n.vizinhos[nome] = v
    return n


def tipos_enviados(acts):
    return [(wire.decode(a.data)[0], a) for a in acts if isinstance(a, core.Send)]


def adverts_infinitos(acts):
    out = []
    for tipo, a in tipos_enviados(acts):
        if tipo == wire.T_ADVERT:
            _, _, mid_payload = wire.decode(a.data)
            stream, server, seq, custo = wire.dec_advert(mid_payload)
            if custo == INF:
                out.append((a.dst, stream, server, seq))
    return out


class TestFdNaoRecomecaAoPerder(unittest.TestCase):
    def test_a_fd_mantem_se_quando_a_rota_se_perde(self):
        r = core.Rota("s", "S", "P", 4.0, 5, now=0.0)
        r.custo = INF
        self.assertEqual(r.fd, 4.0)             # antes recomecava em infinito: qualquer alternativa obsoleta passava por viavel

    def test_a_fd_recomeca_quando_um_anuncio_fresco_adota_uma_rota_nova(self):
        n = no_com_rota()
        r = core.Rota("s", "S", "P", 4.0, 5, now=0.0)
        r.custo, r.origem = INF, None
        n.rotas["s"] = r
        n.atualizar_rota([], "s", "S", "A", 5.0, 6, now=1.0)       # A anuncia 5 (+2 da ligacao) com seq novo
        self.assertEqual(r.origem, "A")
        self.assertEqual((r.custo, r.fd), (7.0, 7.0))


class TestAdvertInfinito(unittest.TestCase):
    def _rota(self, n, alternativa=None):
        r = core.Rota("s", "S", "P", 4.0, 5, now=0.0)
        n.rotas["s"] = r
        if alternativa is not None:
            r.alternativas["A"] = alternativa
            r.seq_por_srv["S"] = (5, 0.0)
        return r

    def test_a_alternativa_que_anuncia_infinito_e_apagada(self):
        n = no_com_rota()
        r = self._rota(n, alternativa=(3.0, 5, "S"))
        n._on_advert_infinito([], 1.0, n.vizinhos["A"], "s", "S", 5)
        self.assertNotIn("A", r.alternativas)
        self.assertEqual(r.origem, "P")                          # a origem nao mexe

    def test_a_origem_que_anuncia_infinito_faz_failover_ja_para_uma_alternativa_viavel(self):
        n = no_com_rota()
        r = self._rota(n, alternativa=(5.0, 5, "S"))            # 5 - 2 = 3 < fd (4): viavel
        r.consumo_local = True                                   # ha interessados: tem de ativar a nova origem
        acts = []
        n._on_advert_infinito(acts, 1.0, n.vizinhos["P"], "s", "S", 5)
        self.assertEqual(r.origem, "A")
        tipos = [t for t, _ in tipos_enviados(acts)]
        self.assertIn(wire.T_ACTIVATE, tipos)
        self.assertIn(wire.T_DEACTIVATE, tipos)                  # larga o antigo pai

    def test_sem_alternativa_o_no_perde_a_rota_e_propaga_o_infinito_aos_vizinhos(self):
        n = no_com_rota()
        r = self._rota(n)
        acts = []
        n._on_advert_infinito(acts, 1.0, n.vizinhos["P"], "s", "S", 5)
        self.assertIsNone(r.origem)
        self.assertEqual(r.custo, INF)
        enviados = adverts_infinitos(acts)
        self.assertEqual([d for d, *_ in enviados], [n.vizinhos["A"].addr, n.vizinhos["P"].addr])
        self.assertTrue(all(x[1:] == ("s", "S", 5) for x in enviados))

    def test_um_infinito_mais_antigo_do_que_a_rota_e_ignorado(self):
        n = no_com_rota()
        r = self._rota(n)
        r.seq = 6                                                # a rota ja tem um anuncio mais recente por P
        n._on_advert_infinito([], 1.0, n.vizinhos["P"], "s", "S", 5)
        self.assertEqual(r.origem, "P")

    def test_um_no_de_ponta_nao_anuncia_nada_e_a_flag_desliga_o_extra(self):
        for kw in ({"no_transit": True}, {"poison": False}):
            n = no_com_rota(**kw)
            self._rota(n)
            acts = []
            n._on_advert_infinito(acts, 1.0, n.vizinhos["P"], "s", "S", 5)
            self.assertEqual(adverts_infinitos(acts), [], kw)

    def test_o_veneno_inverso_diz_infinito_ao_novo_pai_uma_so_vez(self):
        n = no_com_rota()
        self._rota(n)
        acts = []
        n._veneno_inverso(acts)
        self.assertEqual([(d, st, sv) for d, st, sv, _ in adverts_infinitos(acts)], [(n.vizinhos["P"].addr, "s", "S")])
        acts = []
        n._veneno_inverso(acts)                                  # mesma origem: nada
        self.assertEqual(adverts_infinitos(acts), [])


class TestMargemAbsoluta(unittest.TestCase):
    def test_a_melhoria_tem_de_ser_relativa_e_absoluta(self):
        n = no_com_rota()
        self.assertFalse(n._melhor_com_histerese(0.8, 1.3))      # 38 % mais rapida, mas so 0,5 ms: ruido
        self.assertTrue(n._melhor_com_histerese(8.0, 10.0 + 2.0))
        self.assertFalse(n._melhor_com_histerese(9.0, 10.0))     # 1 ms mas so 10 %
        self.assertTrue(core.Node("N", ("10.0.0.254", 9000), hist_abs_ms=0.0)._melhor_com_histerese(0.8, 1.3))

    def test_no_regime_submilisegundo_a_margem_acaba_com_as_trocas_por_ruido(self):
        """Atrasos de ~0,5 ms e variacao de 0,6 ms (como no CORE, custos ~1 ms): sem margem ha trocas de pai sem
        nenhuma falha; com ela nenhuma. (6 sementes, 100 s: 7 trocas contra 0 na medicao feita.)"""
        def trocas(**opts):
            total = 0
            for semente in (1, 2, 5):
                s = monta(opts, escala=0.1, jitter=0.6, semente=semente)
                s.run(100.0)
                total += len([1 for tm, d, x in s.logs if tm >= 20 and (
                    "soft failover" in x or "melhor rota encontrada" in x or "troca de servidor" in x)])
            return total
        self.assertGreater(trocas(hist_abs_ms=0.0), 0)
        self.assertEqual(trocas(), 0)


def monta(opts=None, escala=1.0, jitter=0.0, semente=1):
    t = topo("fig1_denso3_overlay.txt")
    for l in t.links:
        l["delay_ms"] = l["delay_ms"] * escala
    for n, s in SERVE.items():
        t.nodes[n]["streams"] = list(s)
    for n, s in WATCH.items():
        t.nodes[n]["watch"] = list(s)
        t.nodes[n]["no_transit"] = True
    o = {"data_interval": 0.1, "keepalive_dados": True, "rejoin": True}
    o.update(opts or {})
    s = Sim(t, seed=semente, jitter_ms=jitter, node_opts=o)
    s.start_all(spread=0.1)
    return s


def maior_buraco(s, cliente, stream, de, ate):
    ts = [tm for tm, d, x in s.logs if d == cliente and x.startswith(f"DATA [{stream}]") and tm >= de] + [ate]
    return max(b - a for a, b in zip([de] + ts, ts))


def _fd_antiga(self, v):
    """Comportamento antigo do setter: a FD voltava a infinito assim que a rota se perdia."""
    self._custo = v
    self.fd = INF if v == INF else min(self.fd, v)


def segundos_com_ciclo(opts=None, fd_antiga=False, semente=1):
    """O5 e O7 mortos isolam o S2 do resto. Devolve quantos segundos (em passos de 0,25 s, ate aos 80 s) alguma stream
    teve um ciclo na tabela de pais (S1 -> O2 -> O3 -> S1: nos a apontar uns para os outros, sem fonte)."""
    original = core.Rota.custo
    if fd_antiga:
        core.Rota.custo = property(original.fget, _fd_antiga)
    try:
        s = monta(opts, semente=semente, jitter=0.4)
        s.kill("O5", 50.0)
        s.kill("O7", 52.7)
        t, ciclos = 49.0, 0.0
        while t <= 80.0:
            s.run(t)
            ciclos += sum(0.25 for st in ("video1", "video2", "video3", "video4") if tem_ciclo(pais(s, st)))
            t += 0.25
        return ciclos
    finally:
        core.Rota.custo = original


class TestSemRotasFantasma(unittest.TestCase):
    """Antes: 12 s de ciclos de rotas fantasma (6 s em cada uma de duas streams) ate as rotas caducarem. Duas
    defesas independentes, cada uma suficiente: (1) a FD nao recomeca ao perder a rota, (2) o ADVERT com custo
    infinito + veneno inverso apaga as alternativas obsoletas. A rede usa as duas."""

    def test_servidor_isolado_nao_deixa_ciclos_de_rotas(self):
        for semente in (1, 2, 3):
            self.assertEqual(segundos_com_ciclo(semente=semente), 0.0, semente)

    def test_so_a_fd_mantida_ja_evita_os_ciclos(self):
        self.assertEqual(segundos_com_ciclo({"poison": False}), 0.0)

    def test_so_o_advert_infinito_ja_evita_os_ciclos(self):
        self.assertEqual(segundos_com_ciclo(fd_antiga=True), 0.0)

    def test_sem_nenhuma_das_duas_o_ciclo_existia(self):
        """Controlo do proprio teste: com o comportamento original os ciclos aparecem (se isto falhar, os testes acima
        nao provam nada)."""
        self.assertGreater(segundos_com_ciclo({"poison": False}, fd_antiga=True), 0.0)


class TestRejoinAlargado(unittest.TestCase):
    """O3, O6 e O7 mortos: o C2 fica isolado (REJOIN de sempre); o C3 e o C5 ficam com o O5 vivo mas sem caminho
    para o S1: no CORE ficaram sem video1 ate os nos voltarem."""

    def _corre(self, **opts):
        s = monta(opts)
        s.kill("O3", 60.0)
        s.kill("O6", 60.5)
        s.kill("O7", 61.0)
        s.run(110.0)
        return s

    def test_com_o_extra_o_c3_e_o_c5_recuperam_o_video1_pelo_s1(self):
        s = self._corre()
        for c in ("C3", "C5"):
            self.assertLess(maior_buraco(s, c, "video1", 55.0, 110.0), 15.0, c)
        self.assertLess(maior_buraco(s, "C5", "video2", 55.0, 110.0), 15.0)
        # so ha contactos ao bootstrapper do tipo REJOIN e so de nos que perderam caminho
        para_b = [p for p in s.pacotes(para=BOOT) if p[0] > 20]
        self.assertTrue(para_b and all(p[3] == wire.T_REJOIN for p in para_b))
        self.assertEqual({p[1] for p in para_b}, {"C2", "C3", "C5"})

    def test_sem_o_extra_o_limite_antigo_mantem_se(self):
        s = self._corre(rejoin_alargado=False)
        self.assertGreater(maior_buraco(s, "C3", "video1", 55.0, 110.0), 40.0)
        self.assertEqual({p[1] for p in s.pacotes(para=BOOT) if p[0] > 20}, {"C2"})

    def test_com_sem_rejoin_nenhuma_das_formas_contacta_o_bootstrapper(self):
        s = self._corre(rejoin=False)
        self.assertEqual([p for p in s.pacotes(para=BOOT) if p[0] > 20], [])

    def test_a_morte_de_um_servidor_nao_provoca_nenhum_rejoin(self):
        for servidor in ("S1", "S2"):
            s = monta()
            s.kill(servidor, 60.0)
            s.run(130.0)
            self.assertEqual([p for p in s.pacotes(para=BOOT) if p[0] > 20], [], servidor)


if __name__ == "__main__":
    unittest.main()
