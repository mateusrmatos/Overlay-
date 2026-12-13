#!/usr/bin/env python3
"""Le uma captura (.pcap do tcpdump) e descodifica o protocolo do overlay (UDP), sem precisar do Wireshark.

    python3 pcap_resumo.py captura.pcap                      resumo + primeiros pacotes de controlo
    python3 pcap_resumo.py captura.pcap --topology cenarios/fig1.json    (mostra nomes de nos em vez de IPs)
    python3 pcap_resumo.py captura.pcap --tudo               lista todos os pacotes de controlo
    python3 pcap_resumo.py captura.pcap --porta 5000 --max 60

Resume por tipo (HELLO, ACK, ADVERT, ACTIVATE, DEACTIVATE, DATA, ...) e mostra, para cada pacote de controlo,
quem fala com quem, o msg_id e os campos (stream, servidor, seq, custo). Os ACK dizem a que mensagem respondem.
Os DATA aparecem agregados por stream (so e util listar um a um quando se quer ver a numeracao de frames).
So le: nao altera nada.
"""
import argparse
import collections
import json
import os
import socket
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ottlib import wire                                            # noqa: E402

LINK_ETH, LINK_RAW, LINK_SLL, LINK_SLL2 = 1, 101, 113, 276


def le_pcap(caminho):
    """Gera (timestamp, link_type, bytes) para cada pacote do ficheiro."""
    with open(caminho, "rb") as f:
        g = f.read(24)
        if len(g) < 24:
            raise SystemExit("ficheiro pcap vazio ou truncado")
        magic = g[:4]
        if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
            fim, nano = "<", magic[0] == 0x4D
        elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
            fim, nano = ">", magic[3] == 0x4D
        else:
            raise SystemExit("nao e um .pcap classico (se for .pcapng, converte com: editcap -F pcap in.pcapng out.pcap)")
        link = struct.unpack(fim + "I", g[20:24])[0] & 0x0FFFFFFF
        while True:
            h = f.read(16)
            if len(h) < 16:
                return
            ts_s, ts_f, incl, _orig = struct.unpack(fim + "IIII", h)
            dados = f.read(incl)
            yield ts_s + ts_f / (1e9 if nano else 1e6), link, dados


def udp_de(link, dados):
    """(src_ip, src_porta, dst_ip, dst_porta, payload) de um pacote IPv4/UDP, ou None."""
    if link == LINK_SLL2:
        ip = dados[20:]
    elif link == LINK_SLL:
        ip = dados[16:]
    elif link == LINK_ETH:
        ip = dados[14:] if dados[12:14] == b"\x08\x00" else b""
    elif link == LINK_RAW:
        ip = dados
    else:
        return None
    if len(ip) < 28 or ip[0] >> 4 != 4 or ip[9] != 17:
        return None
    ihl = (ip[0] & 0x0F) * 4
    sp, dp, ln, _ = struct.unpack("!HHHH", ip[ihl:ihl + 8])
    return (socket.inet_ntoa(ip[12:16]), sp, socket.inet_ntoa(ip[16:20]), dp, ip[ihl + 8:ihl + ln])


def nomes_da_topologia(caminho):
    if not caminho:
        return {}
    t = json.load(open(caminho))
    m = {}
    for lk in t.get("links", []):
        m[lk["a_addr"]], m[lk["b_addr"]] = lk["a"], lk["b"]
    b = t.get("boot")
    if b:
        m[b["addr"]] = "B"
    return m


def descreve(tipo, payload):
    try:
        if tipo in (wire.T_HELLO, wire.T_REGISTER, wire.T_BYE):
            return f"de {wire.dec_name_msg(payload)}"
        if tipo == wire.T_ADVERT:
            st, srv, seq, custo = wire.dec_advert(payload)
            return f"stream={st} servidor={srv} seq={seq} custo={custo:.1f}ms"
        if tipo in (wire.T_ACTIVATE, wire.T_DEACTIVATE):
            return f"stream={wire.dec_stream_msg(payload)}"
        if tipo == wire.T_DATA:
            st, fs, corpo = wire.dec_data(payload)
            return f"stream={st} frame={fs} ({len(corpo)}B)"
        if tipo == wire.T_REJOIN:
            return f"{wire.dec_rejoin(payload)}"
    except wire.WireError as e:
        return f"(mal formado: {e})"
    return f"{len(payload)}B"


def main():
    ap = argparse.ArgumentParser(description="Resume uma captura do overlay")
    ap.add_argument("pcap")
    ap.add_argument("--topology", help="cenarios/fig1.json, para mostrar nomes em vez de IPs")
    ap.add_argument("--porta", type=int, default=5000, help="porta UDP do overlay (omissao 5000)")
    ap.add_argument("--max", type=int, default=40, help="quantos pacotes de controlo listar (omissao 40)")
    ap.add_argument("--tudo", action="store_true", help="listar todos os pacotes de controlo")
    ap.add_argument("--buracos", type=float, default=0.0, metavar="S",
                    help="lista todos os intervalos entre DATA maiores que S segundos (ex.: 0.3)")
    a = ap.parse_args()
    nome = nomes_da_topologia(a.topology)
    n = lambda ip: nome.get(ip, ip)           # noqa: E731

    por_tipo = collections.Counter()
    pendentes = {}                             # (quem_enviou, msg_id) -> tipo   (para dizer a que o ACK responde)
    data = {}                                  # (origem, stream) -> [n, primeiro_t, ultimo_t, min_frame, max_frame]
    controlo = []
    lista_buracos = []
    ultimo = {}                                # (destino, stream) -> (t, origem): o que o cliente RECEBEU, venha de quem vier
    maior = {}                                 # (destino, stream) -> (duracao, inicio, origem_antes, origem_depois)
    t0 = None
    for ts, link, dados in le_pcap(a.pcap):
        u = udp_de(link, dados)
        if u is None:
            continue
        sip, sp, dip, dp, payload = u
        if a.porta not in (sp, dp):
            continue
        t0 = ts if t0 is None else t0
        try:
            tipo, mid, corpo = wire.decode(payload)
        except wire.WireError:
            por_tipo["(nao e do overlay)"] += 1
            continue
        nt = wire.nome_do_tipo(tipo)
        por_tipo[nt] += 1
        if tipo == wire.T_DATA:
            st, fs, _ = wire.dec_data(corpo)
            d = data.setdefault((n(sip), n(dip), st), [0, ts - t0, ts - t0, fs, fs, 0.0, 0.0])
            ant = ultimo.get((n(dip), st))
            if ant is not None:                  # buraco medido por (destino, stream): um failover muda a origem
                dur_b = (ts - t0) - ant[0]
                if dur_b > maior.get((n(dip), st), (0,))[0]:
                    maior[(n(dip), st)] = (dur_b, ant[0], ant[1], n(sip))
                if a.buracos and dur_b > a.buracos:
                    lista_buracos.append((dur_b, ant[0], ant[1], n(sip), n(dip), st))
            ultimo[(n(dip), st)] = (ts - t0, n(sip))
            if d[0] and (ts - t0) - d[2] > d[5]:
                d[5], d[6] = (ts - t0) - d[2], d[2]          # maior intervalo e onde comecou
            d[0] += 1
            d[2] = ts - t0
            d[3], d[4] = min(d[3], fs), max(d[4], fs)
            continue
        extra = descreve(tipo, corpo)
        if tipo == wire.T_ACK:
            resp = pendentes.get((dip, mid))
            extra = f"confirma {wire.nome_do_tipo(resp)} #{mid}" if resp else f"confirma #{mid}"
        else:
            pendentes[(sip, mid)] = tipo
        controlo.append((ts - t0, n(sip), n(dip), nt, mid, extra))

    print(f"== {a.pcap}: {sum(por_tipo.values())} pacotes do overlay (UDP {a.porta})")
    for k, v in por_tipo.most_common():
        print(f"   {k:<12} {v}")
    if data:
        print("\n== DATA por fluxo (origem -> destino, stream): pacotes, intervalo, frames, maior buraco")
        for (o, d, st), (c, p, u, mn, mx, gap, gap_em) in sorted(data.items()):
            dur = max(u - p, 1e-9)
            print(f"   {o:>4} -> {d:<4} {st:<7} {c:>5} pacotes  de {p:6.2f}s a {u:6.2f}s  "
                  f"(~{(c - 1) / dur:.1f}/s)  frames {mn}..{mx}  maior buraco {gap:.2f}s (a partir de {gap_em:.2f}s)")
    if maior:
        print("\n== Maior buraco por (destino, stream), de qualquer origem  (e a diferenca que o cliente ve num failover)")
        for (d, st), (dur, ini, o1, o2) in sorted(maior.items()):
            print(f"   {d:<4} {st:<7} {dur:5.2f}s  a partir de {ini:7.2f}s   origem {o1 + ' -> ' + o2 if o1 != o2 else o1}")
    if a.buracos:
        print(f"\n== Buracos de DATA maiores que {a.buracos}s: duracao, inicio, fluxo")
        for dur, ini, o, o2, d, st in sorted(lista_buracos, key=lambda x: x[1]):
            troca = f"{o} -> {o2}" if o != o2 else o
            print(f"   {dur:5.2f}s  a partir de {ini:7.2f}s   {d:<4} {st:<7} origem {troca}")
        if not lista_buracos:
            print("   (nenhum)")
    lista = controlo if a.tudo else controlo[:a.max]
    print(f"\n== Controlo ({len(lista)} de {len(controlo)}):   tempo  origem -> destino   tipo  #msg_id  detalhe")
    for t, o, d, nt, mid, extra in lista:
        print(f"   {t:7.3f}s  {o:>4} -> {d:<4}  {nt:<11} #{mid:<5} {extra}")


if __name__ == "__main__":
    main()
