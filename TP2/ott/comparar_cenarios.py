#!/usr/bin/env python3
"""Compara os cenarios do overlay (base / denso / denso3) na SIMULACAO: mesmo underlay (cenario3_core.xml), muda so a
tabela de vizinhos do bootstrapper. Para cada cenario e para cada morte: pior buraco de video num cliente (s) e numero
de contactos ao bootstrapper depois do arranque (REJOIN). Tambem: ligacoes, vizinhos minimos e HELLO/s na rede.

    python3 comparar_cenarios.py            (so le/simula; nao altera nada; ~1 min)
"""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.join(AQUI, "tests"))
from test_fig1_denso3 import corre, topo                       # noqa: E402
from test_fig1_denso import pior_buraco, contactos_ao_bootstrapper, T_KILL   # noqa: E402

CENARIOS = [("base (Figura 1 + S2)", "fig1_overlay.txt"),
            ("denso (>=2 vizinhos)", "fig1_denso_overlay.txt"),
            ("denso3 (>=3 vizinhos)", "fig1_denso3_overlay.txt")]
MORTES = [("nenhuma", []), ("O2", [("O2", T_KILL)]), ("O3", [("O3", T_KILL)]), ("O5", [("O5", T_KILL)]),
          ("O6", [("O6", T_KILL)]), ("O7", [("O7", T_KILL)]),
          ("O2+O7 (2 s depois)", [("O2", T_KILL), ("O7", T_KILL + 2.0)])]

for rot, f in CENARIOS:
    t = topo(f)
    viz = t.tabela_vizinhos()
    s0 = corre(f, [])
    hello = len([p for p in s0.pacotes(tipo=3) if 20 <= p[0] < 50]) / 30.0
    print(f"\n## {rot}: {len(t.links)} ligacoes, vizinhos minimo={min(len(v) for v in viz.values())}, "
          f"HELLO/s na rede={hello:.1f}")
    for nome, kills in MORTES:
        s = corre(f, kills) if kills else s0
        print(f"   morte {nome:20s} pior buraco {pior_buraco(s):5.2f} s   contactos ao bootstrapper: "
              f"{contactos_ao_bootstrapper(s)}")
