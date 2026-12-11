#!/usr/bin/env python3
"""Experiencias A/B na simulacao (reprodutiveis: `python3 experiencias.py`). Alimentam a apreciacao critica do relatorio.

 A) metrica por SALTOS  vs  metrica por ATRASO MEDIDO (RTT): caminho escolhido e latencia real do caminho.
 B) metrica COM perda   vs  SEM perda (--sem-perda): pacotes de video entregues com uma ligacao com perda.
"""
import os
import statistics
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

from ottlib.importar import importar, le_arestas          # noqa: E402
from ottlib.sim import Sim                                # noqa: E402
from ottlib.topology import Topology                      # noqa: E402

CEN = os.path.join(AQUI, "cenarios")
SERVE = {"S1": ["video1", "video2"], "S2": ["video3", "video4"]}
WATCH = {"C1": ["video1", "video3"], "C2": ["video1", "video2"], "C3": ["video1", "video4"],
         "C4": ["video2", "video3"], "C5": ["video1", "video2", "video3", "video4"]}


def topologia(overlay="fig1_overlay.txt", atraso=None, perda=None):
    t = Topology(importar(os.path.join(CEN, "cenario3_core.xml"), le_arestas(os.path.join(CEN, overlay))))
    for n, s in SERVE.items():
        t.nodes[n]["streams"] = list(s)
    for n, s in WATCH.items():
        t.nodes[n]["watch"] = list(s)
        t.nodes[n]["no_transit"] = True
    for (a, b), v in (atraso or {}).items():
        t.link_between(a, b)["delay_ms"] = v
    for (a, b), v in (perda or {}).items():
        t.link_between(a, b)["loss"] = v
    return t


def caminho(s, cliente, stream):
    """Cadeia de origens do cliente ate ao servidor (ground truth: o que a tabela de cada no diz)."""
    no, p = cliente, [cliente]
    while True:
        r = s.logic[no].rotas.get(stream)
        if r is None or r.local or r.origem is None or len(p) > 20:
            return p
        no = r.origem
        p.append(no)


def latencia_real(topo, p):
    return sum(topo.link_between(a, b)["delay_ms"] for a, b in zip(p, p[1:]))


# ------------------------------------------------------------------ A) saltos vs RTT
def experiencia_a():
    cenarios = [
        ("Figura 1 + S2 (atrasos do underlay)", {}),
        ("O2-O7 degradada para 40 ms", {("O2", "O7"): 40.0}),
        ("O6-O7 degradada para 40 ms", {("O6", "O7"): 40.0}),
        ("O2-O7 e O5-O7 a 40 ms", {("O2", "O7"): 40.0, ("O5", "O7"): 40.0}),
    ]
    print("## A) Metrica: saltos vs atraso medido (RTT)\n")
    print("Latencia = soma dos atrasos reais das ligacoes do caminho escolhido (ms), por par (cliente, stream) pedido.\n")
    print("| Cenario | Metrica | Latencia media | Latencia maxima | Saltos medios |")
    print("|---|---|---|---|---|")
    for nome, atraso in cenarios:
        for metrica in ("hops", "srtt"):
            t = topologia(atraso=atraso)
            s = Sim(t, node_opts={"data_interval": 0.1, "keepalive_dados": True, "metric": metrica})
            s.start_all(spread=0.1)
            s.run(40)
            lat, saltos = [], []
            for c, sts in WATCH.items():
                for st in sts:
                    p = caminho(s, c, st)
                    lat.append(latencia_real(t, p))
                    saltos.append(len(p) - 1)
            print(f"| {nome} | {'saltos' if metrica == 'hops' else 'RTT medido'} | {statistics.mean(lat):.1f} ms | "
                  f"{max(lat):.1f} ms | {statistics.mean(saltos):.2f} |")


# ------------------------------------------------------------------ B) perda ligada vs desligada
def entregues(s, cliente, stream, de, ate):
    return len([1 for t, d, x in s.logs if d == cliente and x.startswith(f"DATA [{stream}]") and de <= t < ate])


def experiencia_b(seeds=(1, 2, 3), fim=150.0, de=90.0):
    print("\n## B) Metrica com perda vs so com atraso (--sem-perda)\n")
    print(f"Pacotes de video recebidos pelo C3 (video1) entre {de:.0f} s e {fim:.0f} s "
          f"(esperado {int((fim - de) * 10)} a 10 pacotes/s); media de {len(seeds)} sementes.\n")
    print("| Perda na ligacao O6-O7 | So atraso | Atraso + perda | Caminho do video1 no C3 (so atraso / com perda) |")
    print("|---|---|---|---|")
    for perda in (0.0, 0.05, 0.20):
        res = {}
        for aware in (False, True):
            n, cam = [], None
            for sd in seeds:
                t = topologia(perda={("O6", "O7"): perda})
                s = Sim(t, seed=sd, node_opts={"data_interval": 0.1, "keepalive_dados": True, "loss_aware": aware})
                s.start_all(spread=0.1)
                s.run(fim)
                n.append(entregues(s, "C3", "video1", de, fim))
                cam = " > ".join(reversed(caminho(s, "C3", "video1")))
            res[aware] = (statistics.mean(n), cam)
        print(f"| {perda * 100:.0f}% | {res[False][0]:.0f} | {res[True][0]:.0f} | {res[False][1]}  /  {res[True][1]} |")


if __name__ == "__main__":
    experiencia_a()
    experiencia_b()
