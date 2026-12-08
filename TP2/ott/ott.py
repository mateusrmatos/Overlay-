#!/usr/bin/env python3
"""ott - overlay OTT (TP2 ESR). Marco 1, 2 & Video Streaming (T_DATA).

  Bootstrapper (no B da rede de gestao):
      python3 ott.py bootstrap --topology cenarios/cenario2.json [--port 9000] [--trace]

  Um no Servidor (com pacotes de teste automaticos 1/s):
      python3 ott.py node --name S1 --boot 172.16.0.254:9000 --serve video1 [--trace]

  Um no Servidor (a receber video real do FFmpeg na porta UDP 8888):
      python3 ott.py node --name S1 --boot 172.16.0.254:9000 --serve video1 --ingest-port 8888

  Um no Intermedio (ex. N1):
      python3 ott.py node --name N1 --boot 172.16.0.254:9000 [--trace]

  Um no Cliente (a entregar video real ao FFplay/VLC na porta UDP 9999):
      python3 ott.py node --name C1 --boot 172.16.0.254:9000 --watch video1 --player-port 9999

  Simulacao em tempo virtual (sem rede, sem CORE):
      python3 ott.py sim --topology cenarios/cenario2.json --serve S1:video1 --watch C1:video1 --watch C2:video1
"""
import argparse
import asyncio
import ipaddress
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ottlib import core, estado, runtime, wire   # noqa: E402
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
        raise argparse.ArgumentTypeError(f"endereco invalido {s!r}: use IP:porta, ex. 172.16.0.254:9000")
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


class _IngestProtocol(asyncio.DatagramProtocol):
    """Recebe datagramas de video do FFmpeg local (ex. 127.0.0.1:8888) e injeta no Node."""

    def __init__(self, logic, stream_name, out_sock):
        self.logic = logic
        self.stream_name = stream_name
        self.out_sock = out_sock

    def datagram_received(self, data, addr):
        acts = []
        self.logic.enviar_dados(acts, self.stream_name, payload=data)
        for a in acts:
            if isinstance(a, core.Send):
                try:
                    self.out_sock.sendto(a.data, a.dst)
                except OSError:
                    pass


async def _run_node(a, logic):
    ingest_transport = None
    out_sock = None
    if a.ingest_port and a.serve:
        loop = asyncio.get_running_loop()
        out_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        stream_alvo = a.serve[0]
        ingest_transport, _ = await loop.create_datagram_endpoint(
            lambda: _IngestProtocol(logic, stream_alvo, out_sock),
            local_addr=("127.0.0.1", a.ingest_port),
        )
        print(f"[{a.name}] Ingestao FFmpeg ativa em 127.0.0.1:{a.ingest_port} -> stream '{stream_alvo}'",
              flush=True)
    try:
        await runtime.serve(logic, a.name, a.bind, a.port, a.trace,
                            None if a.sem_estado else a.port + estado.DELTA_PORTA_ESTADO)
    finally:
        if ingest_transport is not None:
            ingest_transport.close()
        if out_sock is not None:
            out_sock.close()


def cmd_bootstrap(a):
    topo = Topology.load(a.topology)
    logic = core.Bootstrapper(topo.tabela_vizinhos())
    port = a.port or topo.boot_addr[1]
    asyncio.run(runtime.serve(logic, "BOOT", a.bind, port, a.trace))


def cmd_node(a):
    player_addr = ("127.0.0.1", a.player_port) if a.player_port else None
    # Se --ingest-port for usado no servidor, desativa os pacotes DATA falsos automaticos (data_interval=0)
    data_interval = 0.0 if a.ingest_port else a.data_interval
    logic = core.Node(
        a.name,
        a.boot,
        streams=a.serve,
        watch=a.watch,
        data_interval=data_interval,
        player_addr=player_addr,
        keepalive_dados=a.keepalive,
    )
    if a.player_port and a.watch:
        print(f"[{a.name}] Saida de video ativa para player local em 127.0.0.1:{a.player_port}", flush=True)
    asyncio.run(_run_node(a, logic))


def _consulta_nos(a):
    topo = Topology.load(a.topology)
    nomes = a.no or sorted(topo.nodes)
    desconhecidos = [n for n in nomes if n not in topo.nodes]
    if desconhecidos:
        raise SystemExit(f"nos desconhecidos: {', '.join(desconhecidos)}; conhecidos: {', '.join(sorted(topo.nodes))}")
    enderecos = {n: (topo.nodes[n]["mgmt"], topo.port + estado.DELTA_PORTA_ESTADO) for n in nomes}
    return asyncio.run(estado.consulta(enderecos, a.timeout))


def cmd_rotas(a):
    estados, faltam = _consulta_nos(a)
    for n in sorted(estados):
        print(estado.formata_tabela(estados[n]))
        print()
    if faltam:
        print("sem resposta: " + ", ".join(sorted(faltam)))


def cmd_arvore(a):
    estados, faltam = _consulta_nos(a)
    print(estado.formata_arvore(estados, a.stream, faltam))
    if a.tabelas:
        print()
        for n in sorted(estados):
            print(estado.formata_tabela(estados[n]))
            print()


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
    n.add_argument("--ingest-port", type=int, default=0,
                   help="porta UDP local onde o Servidor recebe video do FFmpeg (ex. 8888)")
    n.add_argument("--player-port", type=int, default=0,
                   help="porta UDP local para onde o Cliente envia o video recebido (ex. 9999)")
    n.add_argument("--trace", action="store_true")
    n.add_argument("--sem-estado", action="store_true",
                   help="nao abre o servidor de estado (porta overlay+100); Enter/SIGUSR1 mostram a tabela de rotas")
    n.add_argument("--keepalive", action="store_true",
                   help="extra: os dados fazem de keepalive nas arestas ativas (menos HELLO, falha detetada mais depressa)")
    n.add_argument("--data-interval", type=float, default=1.0,
                   help="servidor: intervalo entre pacotes DATA de teste (s)")
    n.set_defaults(fn=cmd_node)

    r = sub.add_parser("rotas", help="mostra a tabela de rotas de um ou mais nos (todos se nao indicar)")
    r.add_argument("--topology", required=True)
    r.add_argument("no", nargs="*", help="nomes dos nos (ex.: O6 C3)")
    r.add_argument("--timeout", type=float, default=0.8)
    r.set_defaults(fn=cmd_rotas)

    t = sub.add_parser("arvore", help="desenha a arvore ativa de cada stream (consulta todos os nos)")
    t.add_argument("--topology", required=True)
    t.add_argument("--stream", help="so esta stream")
    t.add_argument("--tabelas", action="store_true", help="imprime tambem a tabela de cada no")
    t.add_argument("--timeout", type=float, default=0.8)
    t.set_defaults(fn=cmd_arvore, no=None)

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
