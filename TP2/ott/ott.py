#!/usr/bin/env python3
"""ott - overlay OTT (TP2 ESR). Marco 1, 2 & Video Streaming Multi-stream (T_DATA).

  Bootstrapper (no B):
      python3 ott.py bootstrap --topology cenarios/cenario3.json [--port 9000] [--trace]

  Um no Servidor com 2 streams reais do FFmpeg (portas UDP 8888 e 8889):
      python3 ott.py node --name S1 --boot 10.0.20.21:9000 \\
          --ingest video1:8888 --ingest video2:8889

  Um no Servidor simples (pacotes de teste automaticos 1/s):
      python3 ott.py node --name S1 --boot 10.0.20.21:9000 --serve video1 [--trace]

  Um no Intermedio (ex. O2):
      python3 ott.py node --name O2 --boot 10.0.20.21:9000 [--trace]

  Um no Cliente a ver 2 streams em players separados (portas UDP 9999 e 9998):
      python3 ott.py node --name C4 --boot 10.0.20.21:9000 \\
          --player video1:9999 --player video2:9998

  Simulacao em tempo virtual (sem rede, sem CORE):
      python3 ott.py sim --topology cenarios/cenario3.json --serve O1:video1 --watch O4:video1
"""
import argparse
import asyncio
import ipaddress
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ottlib import core, runtime, wire      # noqa: E402
from ottlib.sim import Sim                  # noqa: E402
from ottlib.topology import Topology        # noqa: E402


def parse_addr(s):
    ip, _, port = s.partition(":")
    try:
        ipaddress.IPv4Address(ip)
        p = int(port) if port else 9000
        if not 1 <= p <= 65535:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(f"endereco invalido {s!r}: use IP:porta, ex. 10.0.20.21:9000")
    return ip, p


def node_name(s):
    try:
        wire.enc_name_msg(wire.T_REGISTER, 0, s)
    except wire.WireError:
        raise argparse.ArgumentTypeError(f"nome invalido {s!r}: use 1 a 31 caracteres ASCII, ex. N1")
    return s


def parse_node_stream(s):
    """Formato NO:STREAM (ex. S1:video1 ou C1:video1) para o simulador."""
    no, sep, stream = s.partition(":")
    if not sep:
        raise argparse.ArgumentTypeError(f"formato invalido {s!r}: use NO:STREAM, ex. S1:video1")
    return node_name(no), node_name(stream)


def parse_stream_port(s):
    """Formato STREAM:PORTA (ex. video1:8888) para --ingest e --player."""
    stream, sep, port_s = s.partition(":")
    if not sep:
        raise argparse.ArgumentTypeError(f"formato invalido {s!r}: use STREAM:PORTA, ex. video1:8888")
    stream = node_name(stream)
    try:
        p = int(port_s)
        if not 1 <= p <= 65535:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(f"porta invalida em {s!r}: use um inteiro entre 1 e 65535")
    return stream, p


class _IngestProtocol(asyncio.DatagramProtocol):
    """Recebe datagramas de video do FFmpeg local e injeta no Node atraves do Runtime (porta 5000)."""

    def __init__(self, rt, stream_name):
        self.rt = rt
        self.stream_name = stream_name

    def datagram_received(self, data, addr):
        acts = []
        self.rt.logic.enviar_dados(acts, self.stream_name, payload=data)
        if acts:
            self.rt.run(acts)


async def _run_node(a, logic, ingest_map):
    ingest_transports = []

    async def _setup_ingest(rt):
        loop = asyncio.get_running_loop()
        for stream_name, port in ingest_map.items():
            tr, _ = await loop.create_datagram_endpoint(
                lambda s=stream_name: _IngestProtocol(rt, s),
                local_addr=("127.0.0.1", port),
            )
            ingest_transports.append(tr)
            print(f"[{a.name}] Ingestao FFmpeg ativa em 127.0.0.1:{port} -> stream '{stream_name}'",
                  flush=True)

    try:
        await runtime.serve(
            logic, a.name, a.bind, a.port, a.trace,
            on_ready=_setup_ingest if ingest_map else None,
        )
    finally:
        for tr in ingest_transports:
            tr.close()


def cmd_bootstrap(a):
    topo = Topology.load(a.topology)
    logic = core.Bootstrapper(topo.tabela_vizinhos())
    port = a.port or topo.boot_addr[1]
    asyncio.run(runtime.serve(logic, "BOOT", a.bind, port, a.trace))


def cmd_node(a):
    # Constroi mapa de ingestao {stream: porta} e garante que cada stream e servida
    streams = list(dict.fromkeys(a.serve))
    ingest_map = {}
    used_ingest_ports = {}
    for stream, port in a.ingest:
        if port in used_ingest_ports and used_ingest_ports[port] != stream:
            raise SystemExit(
                f"erro: porta de ingestao {port} atribuida a duas streams "
                f"({used_ingest_ports[port]} e {stream})"
            )
        ingest_map[stream] = port
        used_ingest_ports[port] = stream
        if stream not in streams:
            streams.append(stream)

    # Compatibilidade com --ingest-port (associa a primeira stream de --serve)
    if a.ingest_port:
        if not streams:
            raise SystemExit("erro: --ingest-port requer --serve <stream> (ou use --ingest STREAM:PORTA)")
        alvo = streams[0]
        if a.ingest_port in used_ingest_ports and used_ingest_ports[a.ingest_port] != alvo:
            raise SystemExit(f"erro: porta de ingestao {a.ingest_port} ja usada por {used_ingest_ports[a.ingest_port]}")
        ingest_map.setdefault(alvo, a.ingest_port)

    # Constroi mapa de players {stream: ("127.0.0.1", porta)} e garante que cada stream e pedida
    watch = list(dict.fromkeys(a.watch))
    player_addrs = {}
    for stream, port in a.player:
        player_addrs[stream] = ("127.0.0.1", port)
        if stream not in watch:
            watch.append(stream)
    player_addr = ("127.0.0.1", a.player_port) if a.player_port else None

    logic = core.Node(
        a.name,
        a.boot,
        streams=streams,
        watch=watch,
        data_interval=a.data_interval,
        player_addr=player_addr,
        player_addrs=player_addrs,
        ingested_streams=ingest_map.keys(),
        keepalive_dados=a.keepalive,
    )
    for stream, (ip, port) in player_addrs.items():
        print(f"[{a.name}] Saida de video '{stream}' ativa para player local em {ip}:{port}", flush=True)
    if player_addr and any(s not in player_addrs for s in watch):
        print(f"[{a.name}] Saida de video por omissao ativa em {player_addr[0]}:{player_addr[1]}", flush=True)

    asyncio.run(_run_node(a, logic, ingest_map))


def cmd_sim(a):
    topo = Topology.load(a.topology)
    for no, stream in a.serve:
        if no in topo.nodes:
            topo.nodes[no].setdefault("streams", []).append(stream)
    for no, stream in a.watch:
        if no in topo.nodes:
            topo.nodes[no].setdefault("watch", []).append(stream)
    s = Sim(topo, seed=a.seed, mgmt_loss=a.loss_gestao, verbose=True,
            node_opts={"keepalive_dados": a.keepalive, "data_interval": a.data_interval})
    s.start_all(spread=a.spread)
    if a.kill:
        s.kill(a.kill, a.kill_at)
        if a.restart_at is not None:
            s.restart(a.kill, a.restart_at)
    s.run(a.ate)
    if not a.sem_trace:
        print("\n--- trace de pacotes ---")
        print(s.formata_trace())


def cmd_importar_core(a):
    from ottlib.importar import importar, le_arestas
    d = importar(a.xml, le_arestas(a.overlay), base_ms=a.base_ms)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    print(f"{a.out}: {len(d['nodes'])} nos overlay, {len(d['links'])} ligacoes, "
          f"bootstrapper em {d['boot']['addr']}:{d['boot']['port']}")
    for l in d["links"]:
        print(f"  {l['a']:>3}-{l['b']:<3} {l['delay_ms']:6.1f} ms   via {' > '.join(l['via'])}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("bootstrap")
    b.add_argument("--topology", required=True)
    b.add_argument("--port", type=int, default=0)
    b.add_argument("--bind", default="0.0.0.0")
    b.add_argument("--trace", action="store_true")
    b.set_defaults(fn=cmd_bootstrap)

    n = sub.add_parser("node")
    n.add_argument("--name", required=True, type=node_name)
    n.add_argument("--boot", required=True, type=parse_addr, help="IP:porta do bootstrapper")
    n.add_argument("--port", type=int, default=5000)
    n.add_argument("--bind", default="0.0.0.0", help="so para testes locais (loopback)")
    n.add_argument("--serve", action="append", default=[], type=node_name,
                   help="nome de stream local que este servidor disponibiliza (pode repetir-se)")
    n.add_argument("--watch", action="append", default=[], type=node_name,
                   help="nome de stream que este cliente quer consumir (pode repetir-se)")
    n.add_argument("--ingest", action="append", default=[], type=parse_stream_port,
                   help="STREAM:PORTA para ingestao FFmpeg local (pode repetir-se, ex. video1:8888)")
    n.add_argument("--player", action="append", default=[], type=parse_stream_port,
                   help="STREAM:PORTA para entregar video ao player local (pode repetir-se, ex. video1:9999)")
    n.add_argument("--ingest-port", type=int, default=0,
                   help="(compatibilidade) porta UDP local para a primeira stream de --serve")
    n.add_argument("--player-port", type=int, default=0,
                   help="(compatibilidade) porta UDP local por omissao para o player")
    n.add_argument("--trace", action="store_true")
    n.add_argument("--keepalive", action="store_true",
                   help="extra: os dados fazem de keepalive nas arestas ativas (menos HELLO, falha detetada mais depressa)")
    n.add_argument("--data-interval", type=float, default=1.0,
                   help="servidor: intervalo entre pacotes DATA de teste (s)")
    n.set_defaults(fn=cmd_node)

    s = sub.add_parser("sim")
    s.add_argument("--topology", required=True)
    s.add_argument("--spread", type=float, default=0.5, help="intervalo entre arranques (s)")
    s.add_argument("--loss-gestao", type=float, default=0.0)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--ate", type=float, default=15.0)
    s.add_argument("--serve", action="append", default=[], type=parse_node_stream,
                   help="NO:STREAM que um servidor anuncia (ex. --serve S1:video1)")
    s.add_argument("--watch", action="append", default=[], type=parse_node_stream,
                   help="NO:STREAM que um cliente pede (ex. --watch C1:video1)")
    s.add_argument("--kill", metavar="NO", help="mata este no durante a simulacao")
    s.add_argument("--kill-at", type=float, default=10.0, help="instante da morte (s)")
    s.add_argument("--restart-at", type=float, default=None, help="instante em que o no ressuscita (s)")
    s.add_argument("--keepalive", action="store_true", help="liga o extra dados-como-keepalive")
    s.add_argument("--data-interval", type=float, default=1.0, help="intervalo entre DATA (s)")
    s.add_argument("--sem-trace", action="store_true", help="nao imprime o trace de pacotes")
    s.set_defaults(fn=cmd_sim)

    i = sub.add_parser("importar-core", help="gera a topologia JSON a partir de um XML exportado do CORE")
    i.add_argument("--xml", required=True)
    i.add_argument("--overlay", required=True, help="ficheiro de arestas do overlay (A-B por linha)")
    i.add_argument("--out", required=True)
    i.add_argument("--base-ms", type=float, default=1.0,
                   help="atraso assumido por ligacao do underlay sem netem (ms)")
    i.set_defaults(fn=cmd_importar_core)

    a = p.parse_args()
    try:
        a.fn(a)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
