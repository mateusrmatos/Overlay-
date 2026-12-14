#!/usr/bin/env python3
"""ott - overlay OTT (TP2 ESR). Marco 1, 2, Multi-stream, Consola Interativa & ABR.

  Bootstrapper (no B):
      python3 ott.py bootstrap --topology cenarios/fig1.json [--port 9000] [--trace]

  Um no Servidor com 2 qualidades reais do FFmpeg (HD na 8888, SD na 8889):
      python3 ott.py node --name S2 --boot 10.0.20.21:9000 \\
          --ingest canal_hd:8888 --ingest canal_sd:8889

  Um no Cliente com ABR automatico HD <-> SD na porta 9999 do FFplay:
      python3 ott.py node --name C2 --boot 10.0.20.21:9000 \\
          --no-transit --abr canal_hd:canal_sd:9999

  Um no Cliente a ver 2 streams em players separados (portas UDP 9999 e 9998):
      python3 ott.py node --name C4 --boot 10.0.20.21:9000 \\
          --no-transit --player s1_v1:9999 --player s2_v1:9998

  Simulacao em tempo virtual (sem rede, sem CORE):
      python3 ott.py sim --topology cenarios/fig1.json --serve S1:video1 --watch C3:video1
"""
import argparse
import asyncio
import ipaddress
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ottlib import core, estado, mjpeg, runtime, wire   # noqa: E402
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


def parse_mjpeg(s):
    """Formato STREAM:FICHEIRO[:FPS] para --mjpeg (o ficheiro pode ter ':' no fim so se FPS for numerico)."""
    stream, sep, resto = s.partition(":")
    if not sep or not resto:
        raise argparse.ArgumentTypeError("formato esperado STREAM:FICHEIRO[:FPS]")
    fps = 20.0
    cam, sep2, ult = resto.rpartition(":")
    if sep2:
        try:
            fps = float(ult)
            resto = cam
        except ValueError:
            pass
    if fps <= 0:
        raise argparse.ArgumentTypeError("FPS tem de ser > 0")
    return node_name(stream), resto, fps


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


def parse_abr_spec(s):
    """Formato HD:SD:PORTA (ex. canal_hd:canal_sd:9999) para --abr."""
    partes = s.split(":")
    if len(partes) != 3:
        raise argparse.ArgumentTypeError(
            f"formato invalido {s!r}: use HD:SD:PORTA, ex. canal_hd:canal_sd:9999"
        )
    hd, sd = node_name(partes[0]), node_name(partes[1])
    if hd == sd:
        raise argparse.ArgumentTypeError("as streams HD e SD do --abr tem de ter nomes diferentes")
    try:
        p = int(partes[2])
        if not 1 <= p <= 65535:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(f"porta invalida em {s!r}: use um inteiro entre 1 e 65535")
    return hd, sd, p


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


async def _mjpeg_loop(rt, stream, caminho, fps):
    """Estrategia 1: le o .Mjpeg do livro, fragmenta cada frame e injeta-a como DATA (em ciclo)."""
    n = 0
    periodo = 1.0 / fps
    loop = asyncio.get_running_loop()
    prox = loop.time()
    while True:
        for jpg in mjpeg.le_frames(caminho):
            n += 1
            acts = []
            for frag in mjpeg.fragmenta(n, jpg, core.MAX_PAYLOAD):
                rt.logic.enviar_dados(acts, stream, payload=frag)
            if acts:
                rt.run(acts)
            prox += periodo
            if prox < loop.time() - 1.0:         # ficou muito atras (maquina lenta): nao envia rajadas para compensar
                prox = loop.time()
            await asyncio.sleep(max(0.0, prox - loop.time()))
        if n == 0:
            raise SystemExit(f"erro: {caminho} nao tem frames .Mjpeg validas")


# ------------------------------------------------------------------ consola interativa (stdin)
def _valida_stream_cmd(nome):
    try:
        wire.enc_name_msg(wire.T_REGISTER, 0, nome)
        return True
    except wire.WireError:
        return False


def _print_vizinhos(rt):
    viz = rt.logic.vizinhos
    if not viz:
        rt.say("vizinhos: (nenhum)")
        return
    rt.say("--- VIZINHOS ---")
    for nome in sorted(viz):
        v = viz[nome]
        est = "VIVO" if v.alive else "MORTO"
        srtt = f"{v.srtt * 1000:.1f}ms" if v.srtt is not None else "-"
        min_r = f"{v.min_rtt * 1000:.1f}ms" if getattr(v, "min_rtt", None) is not None else "-"
        loss = f"{getattr(v, 'loss', 0.0) * 100:.0f}%"
        custo = f"{rt.logic.custo_ligacao(nome):.1f}ms" if v.alive else "-"
        rt.say(f"  {nome:<6} {v.addr[0]:<15} {est:<5} srtt={srtt:<7} min={min_r:<7} loss={loss:<4} custo={custo}")


def _print_rotas(rt):
    rotas = rt.logic.rotas
    if not rotas:
        rt.say("rotas: (nenhuma)")
        return
    rt.say("--- TABELA DE ROTAS ---")
    for nome in sorted(rotas):
        r = rotas[nome]
        est = "ATIVA" if r.ativa else ("INATIVA" if r.tem_montante else "SEM_ORIGEM")
        orig = "LOCAL" if r.local else str(r.origem)
        dsts = list(sorted(r.destinos))
        if r.consumo_local:
            dsts.append("LOCAL")
        dst_str = ",".join(dsts) or "-"
        custo = f"{r.custo:.1f}" if r.custo != float("inf") else "inf"
        frames = f"tx={r.frames_enviadas}" if r.local else f"rx={r.frames_recebidas}"
        alts = ", ".join(
            f"{v}({tup[0]:.1f})" for v, tup in sorted(r.alternativas.items())
        ) or "-"
        rt.say(f"  {r.stream:<10} srv={str(r.server):<4} orig={orig:<6} custo={custo:<6} "
               f"est={est:<10} dst=[{dst_str}] {frames} alt=[{alts}]")


def _print_abr(rt):
    regras = getattr(rt.logic, "abr_regras", ())
    if not regras:
        return
    rt.say("--- ABR (ADAPTIVE BITRATE) ---")
    for r in regras:
        qual = "HD" if r.atual == r.hd else "SD"
        p_addr = rt.logic.player_addrs.get(r.atual, rt.logic.player_addr)
        p_txt = f" player={p_addr[1]}" if p_addr else ""
        rt.say(f"  {r.hd} <-> {r.sd} | atual={r.atual} ({qual}) "
               f"perda_jan={r.ultima_perda * 100:.1f}% espera_up={r.upgrade_wait:.0f}s{p_txt}")

def _format_status(rt):
    logic = rt.logic
    desej = ",".join(sorted(logic.desejadas)) or "-"
    modo = "keepalive-dados" if logic.keepalive_dados else "baseline"
    nt = " no-transit=ON" if getattr(logic, "no_transit", False) else ""
    linhas = [
        f"[{rt.name}] t={rt.now():.1f}s | estado={logic.state} metrica={logic.metric} "
        f"modo={modo}{nt} trace={'ON' if rt.trace else 'OFF'} desejadas=[{desej}]",
        "",
        "--- VIZINHOS ---",
    ]
    for nome in sorted(logic.vizinhos):
        v = logic.vizinhos[nome]
        est = "VIVO" if v.alive else "MORTO"
        srtt = f"{v.srtt * 1000:.1f}ms" if v.srtt is not None else "-"
        min_r = f"{v.min_rtt * 1000:.1f}ms" if getattr(v, "min_rtt", None) is not None else "-"
        loss = f"{getattr(v, 'loss', 0.0) * 100:.0f}%"
        custo = f"{logic.custo_ligacao(nome):.1f}ms" if v.alive else "-"
        linhas.append(f"  {nome:<6} {v.addr[0]:<15} {est:<5} srtt={srtt:<7} min={min_r:<7} loss={loss:<4} custo={custo}")
    linhas += ["", "--- TABELA DE ROTAS ---"]
    for nome in sorted(logic.rotas):
        r = logic.rotas[nome]
        est = "ATIVA" if r.ativa else ("INATIVA" if r.tem_montante else "SEM_ORIGEM")
        orig = "LOCAL" if r.local else str(r.origem)
        dsts = list(sorted(r.destinos)) + (["LOCAL"] if r.consumo_local else [])
        custo = f"{r.custo:.1f}" if r.custo != float("inf") else "inf"
        frames = f"tx={r.frames_enviadas}" if r.local else f"rx={r.frames_recebidas}"
        alts = ", ".join(f"{v}({tup[0]:.1f})" for v, tup in sorted(r.alternativas.items())) or "-"
        linhas.append(
            f"  {r.stream:<10} srv={str(r.server):<4} orig={orig:<6} custo={custo:<6} "
            f"est={est:<10} dst=[{','.join(dsts) or '-'}] {frames} alt=[{alts}]"
        )
    regras = getattr(logic, "abr_regras", ())
    if regras:
        linhas += ["", "--- ABR (ADAPTIVE BITRATE) ---"]
        for r in regras:
            qual = "HD" if r.atual == r.hd else "SD"
            p_addr = logic.player_addrs.get(r.atual, logic.player_addr)
            p_txt = f" player={p_addr[1]}" if p_addr else ""
            linhas.append(
                f"  {r.hd} <-> {r.sd} | atual={r.atual} ({qual}) "
                f"perda_jan={r.ultima_perda * 100:.1f}% espera_up={r.upgrade_wait:.0f}s{p_txt}"
            )
    return "\n".join(linhas)

def _handle_node_cmd(rt, line):
    parts = line.split()
    if not parts:
        return
    cmd, args = parts[0].lower(), parts[1:]
    logic = rt.logic

    if cmd in ("help", "h", "?"):
        rt.say("comandos disponiveis:")
        rt.say("  status (s)                - resumo do no, vizinhos, rotas e ABR")
        rt.say("  rotas (r)                 - tabela de rotas detalhada")
        rt.say("  vizinhos (v)              - lista de vizinhos com srtt, min_rtt, loss e custo")
        rt.say("  watch <stream> [porta]    - subscrever stream (porta UDP local opcional)")
        rt.say("  leave <stream>            - cancelar subscricao de uma stream")
        rt.say("  switch <stream>           - trocar de canal mantendo a porta do player atual")
        rt.say("  abr <hd> <sd> [porta]     - ativar ABR automatico HD <-> SD")
        rt.say("  abr off                   - desativar regras ABR")
        rt.say("  stats [reset]             - (cliente) recebidos/perdidos/duplicados/maior buraco por stream; so visualizacao")
        rt.say("  trace (t)                 - ligar/desligar trace de pacotes em direto")
        rt.say("  quit (q)                  - sair de proposito: avisa os vizinhos (BYE). Ctrl+C = crash, sem aviso")
        return

    if cmd == "stats":
        if args and args[0].lower() == "reset":
            logic.zera_estatisticas()
            rt.say("estatisticas a zero")
        else:
            rt.say(estado.formata_stats(logic.name, logic.estatisticas(rt.now())))
        return

    if cmd in ("vizinhos", "v"):
        _print_vizinhos(rt)
        return

    if cmd in ("rotas", "r"):
        _print_rotas(rt)
        return

    if cmd in ("status", "s"):
        desej = ",".join(sorted(logic.desejadas)) or "-"
        modo = "keepalive-dados" if logic.keepalive_dados else "baseline"
        nt = " no-transit=ON" if getattr(logic, "no_transit", False) else ""
        rt.say(f"estado={logic.state} metrica={logic.metric} modo={modo}{nt} "
               f"trace={'ON' if rt.trace else 'OFF'} desejadas=[{desej}]")
        _print_vizinhos(rt)
        _print_rotas(rt)
        _print_abr(rt)
        return

    if cmd in ("trace", "t"):
        rt.trace = not rt.trace
        rt.say(f"trace {'LIGADO' if rt.trace else 'DESLIGADO'}")
        return

    if cmd == "abr":
        if not args:
            if logic.abr_regras:
                _print_abr(rt)
            else:
                rt.say("ABR inativo (uso: abr <hd> <sd> [porta]  ou  abr off)")
            return
        if args[0].lower() == "off":
            n = logic.remover_abr()
            rt.say(f"ABR desativado ({n} regra(s) removida(s))")
            return
        if len(args) < 2 or not _valida_stream_cmd(args[0]) or not _valida_stream_cmd(args[1]) or args[0] == args[1]:
            rt.say("uso: abr <stream_hd> <stream_sd> [porta_player]")
            return
        hd, sd = args[0], args[1]
        p_addr = None
        if len(args) >= 3:
            try:
                porta = int(args[2])
                if not 1 <= porta <= 65535:
                    raise ValueError
                p_addr = ("127.0.0.1", porta)
            except ValueError:
                rt.say(f"porta invalida: {args[2]!r}")
                return
        acts = []
        logic.configurar_abr(acts, hd, sd, player_addr=p_addr)
        rt.run(acts)
        return

    if cmd in ("watch", "w"):
        if not args or not _valida_stream_cmd(args[0]):
            rt.say("uso: watch <stream> [porta_player]")
            return
        stream = args[0]
        if len(args) >= 2:
            try:
                porta = int(args[1])
                if not 1 <= porta <= 65535:
                    raise ValueError
            except ValueError:
                rt.say(f"porta invalida: {args[1]!r}")
                return
            logic.player_addrs[stream] = ("127.0.0.1", porta)
        acts = []
        logic.pedir_stream(acts, stream)
        rt.run(acts)
        if stream not in logic.rotas:
            rt.say(f"stream '{stream}' marcada como desejada (aguarda ADVERT)")
        elif not acts:
            rt.say(f"stream '{stream}' ja esta em consumo local")
        return

    if cmd in ("leave", "l"):
        if not args:
            rt.say("uso: leave <stream>")
            return
        stream = args[0]
        if logic.remover_abr(stream):
            rt.say(f"regra ABR associada a '{stream}' desativada")
        acts = []
        estava = stream in logic.desejadas or (
            stream in logic.rotas and logic.rotas[stream].consumo_local
        )
        logic.deixar_stream(acts, stream)
        rt.run(acts)
        if not estava:
            rt.say(f"nao estavas a ver '{stream}'")
        elif not acts:
            rt.say(f"subscricao de '{stream}' removida")
        return

    if cmd in ("switch", "sw"):
        if not args or not _valida_stream_cmd(args[0]):
            rt.say("uso: switch <nova_stream>")
            return
        nova = args[0]
        if logic.remover_abr():
            rt.say("ABR desativado devido a troca manual de canal")
        antigas = sorted(
            {s for s in logic.desejadas if s != nova}
            | {s for s, r in logic.rotas.items() if r.consumo_local and s != nova}
        )
        # Reutiliza a porta do player do canal anterior se o novo canal nao tiver porta propria
        if nova not in logic.player_addrs:
            p_addr = None
            for s in antigas:
                if s in logic.player_addrs:
                    p_addr = logic.player_addrs[s]
                    break
            if p_addr is None:
                p_addr = logic.player_addr
            if p_addr is not None:
                logic.player_addrs[nova] = p_addr

        acts = []
        for s in antigas:
            logic.deixar_stream(acts, s)
        logic.pedir_stream(acts, nova)
        rt.run(acts)
        p_info = logic.player_addrs.get(nova, logic.player_addr)
        p_txt = f" -> player {p_info[0]}:{p_info[1]}" if p_info else ""
        rt.say(f"troca de canal: [{','.join(antigas) or '-'}] -> {nova}{p_txt}")
        return

    if cmd in ("quit", "exit", "q"):
        rt.say("a encerrar no (saida ordenada: aviso os vizinhos)...")
        rt.run(rt.logic.despedir(rt.now()))
        if rt.stop_event is not None:          # pequeno atraso: o socket tem de enviar os BYE antes de fechar
            asyncio.get_running_loop().call_later(0.2, rt.stop_event.set)
        return

    rt.say(f"comando desconhecido: {cmd!r} (escreve 'help' para ver a lista)")


async def _run_node(a, logic, ingest_map, mjpeg_map=None):
    ingest_transports = []
    mjpeg_tasks = []
    status_task = None
    status_path = f"/tmp/ott_status_{a.name}.txt"

    async def _status_loop(rt):
        tmp = f"{status_path}.tmp"
        while True:
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(_format_status(rt) + "\n")
                os.replace(tmp, status_path)
            except OSError:
                pass
            await asyncio.sleep(1.0)

    async def _setup_ingest(rt):
        nonlocal status_task
        loop = asyncio.get_running_loop()
        for stream_name, port in ingest_map.items():
            tr, _ = await loop.create_datagram_endpoint(
                lambda s=stream_name: _IngestProtocol(rt, s),
                local_addr=("127.0.0.1", port),
            )
            ingest_transports.append(tr)
            print(f"[{a.name}] Ingestao FFmpeg ativa em 127.0.0.1:{port} -> stream '{stream_name}'",
                  flush=True)
        for stream_name, caminho, fps in (mjpeg_map or []):
            mjpeg_tasks.append(asyncio.create_task(_mjpeg_loop(rt, stream_name, caminho, fps)))
            print(f"[{a.name}] Mjpeg ativo: {caminho} a {fps:g} fps -> stream '{stream_name}'", flush=True)
        status_task = asyncio.create_task(_status_loop(rt))
        if sys.stdin is not None and sys.stdin.isatty():
            print(f"[{a.name}] Consola interativa ativa (escreve 'help' + Enter)", flush=True)

    try:
        await runtime.serve(
            logic, a.name, a.bind, a.port, a.trace,
            on_ready=_setup_ingest,
            on_line=_handle_node_cmd,
            status_port=None if a.sem_estado else a.port + estado.DELTA_PORTA_ESTADO,
        )
    finally:
        if status_task is not None:
            status_task.cancel()
        for t in mjpeg_tasks:
            t.cancel()
        for tr in ingest_transports:
            tr.close()


def cmd_bootstrap(a):
    topo = Topology.load(a.topology)
    logic = core.Bootstrapper(topo.tabela_vizinhos(), no_transit=topo.sem_transito())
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

    # Estrategia 1: --mjpeg STREAM:FICHEIRO[:FPS] (le o ficheiro e injeta frames fragmentadas)
    mjpeg_map = list(a.mjpeg)
    for stream, caminho, _ in mjpeg_map:
        if stream in ingest_map:
            raise SystemExit(f"erro: a stream {stream} tem --ingest e --mjpeg ao mesmo tempo")
        if not os.path.isfile(caminho):
            raise SystemExit(f"erro: ficheiro Mjpeg nao encontrado: {caminho}")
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

    # Constroi mapa de players {stream: ("127.0.0.1", porta)} e pares ABR
    watch = list(dict.fromkeys(a.watch))
    player_addrs = {}
    for stream, port in a.player:
        player_addrs[stream] = ("127.0.0.1", port)
        if stream not in watch:
            watch.append(stream)

    abr_pairs = []
    for hd, sd, port in a.abr:
        player_addrs[hd] = ("127.0.0.1", port)
        player_addrs[sd] = ("127.0.0.1", port)
        abr_pairs.append((hd, sd))
        if hd not in watch:
            watch.append(hd)
        if sd in watch:
            watch.remove(sd)

    player_addr = ("127.0.0.1", a.player_port) if a.player_port else None

    logic = core.Node(
        a.name,
        a.boot,
        streams=streams,
        watch=watch,
        data_interval=a.data_interval,
        player_addr=player_addr,
        player_addrs=player_addrs,
        ingested_streams=set(ingest_map) | {m[0] for m in mjpeg_map},
        abr_pairs=abr_pairs,
        keepalive_dados=a.keepalive,
        no_transit=a.no_transit,
        rejoin=not a.sem_rejoin,
        poison=not a.sem_custo_infinito,
        hist_abs_ms=a.hist_abs_ms,
        rejoin_alargado=not a.sem_rejoin_alargado,
        loss_aware=not a.sem_perda,
    )
    if a.no_transit:
        print(f"[{a.name}] Modo no-transit ativo (nao reencaminha ADVERT de terceiros)", flush=True)
    for hd, sd, port in a.abr:
        print(f"[{a.name}] ABR ativo: '{hd}' <-> '{sd}' no player local 127.0.0.1:{port}", flush=True)
    for stream, (ip, port) in player_addrs.items():
        if not any(stream in (hd, sd) for hd, sd, _ in a.abr):
            print(f"[{a.name}] Saida de video '{stream}' ativa para player local em {ip}:{port}", flush=True)
    if player_addr and any(s not in player_addrs for s in watch):
        print(f"[{a.name}] Saida de video por omissao ativa em {player_addr[0]}:{player_addr[1]}", flush=True)

    asyncio.run(_run_node(a, logic, ingest_map, mjpeg_map))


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
    d = importar(a.xml, le_arestas(a.overlay), base_ms=a.base_ms, so_usados=a.so_usados)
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
                   help="STREAM:PORTA para ingestao FFmpeg local (pode repetir-se, ex. canal_hd:8888)")
    n.add_argument("--mjpeg", action="append", default=[], type=parse_mjpeg,
                   help="Estrategia 1: STREAM:FICHEIRO[:FPS] le um .Mjpeg do livro (omissao 20 fps, em ciclo) "
                        "e envia cada frame fragmentada em DATA (ex. video1:media/movie.Mjpeg)")
    n.add_argument("--player", action="append", default=[], type=parse_stream_port,
                   help="STREAM:PORTA para entregar video ao player local (pode repetir-se, ex. canal_hd:9999)")
    n.add_argument("--abr", action="append", default=[], type=parse_abr_spec,
                   help="extra ABR: HD:SD:PORTA (ex. canal_hd:canal_sd:9999)")
    n.add_argument("--ingest-port", type=int, default=0,
                   help="(compatibilidade) porta UDP local para a primeira stream de --serve")
    n.add_argument("--player-port", type=int, default=0,
                   help="(compatibilidade) porta UDP local por omissao para o player")
    n.add_argument("--trace", action="store_true")
    n.add_argument("--sem-estado", action="store_true",
                   help="nao abre o servidor de estado (porta overlay+100); SIGUSR1 mostra a tabela de rotas")
    n.add_argument("--keepalive", action="store_true",
                   help="extra: os dados fazem de keepalive nas arestas ativas (menos HELLO, falha detetada mais depressa)")
    n.add_argument("--sem-custo-infinito", action="store_true",
                   help="desliga o extra ADVERT com custo infinito (o no perde a rota em silencio)")
    n.add_argument("--hist-abs-ms", type=float, default=core.HIST_ABS_MS,
                   help="extra: margem absoluta da histerese em ms (0 = so os 15%% relativos)")
    n.add_argument("--sem-rejoin-alargado", action="store_true",
                   help="REJOIN so no isolamento total (nao tambem com vizinhos vivos mas sem rota)")
    n.add_argument("--sem-rejoin", action="store_true",
                   help="desliga o extra da morte catastrofica (pedir vizinhos novos ao bootstrapper)")
    n.add_argument("--sem-perda", action="store_true",
                   help="experiencia A/B: a metrica ignora a perda de pacotes (so atraso medido)")
    n.add_argument("--no-transit", action="store_true",
                   help="modo cliente/folha: nao reencaminha ADVERT nem trafego para outros vizinhos")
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
    i.add_argument("--so-usados", action="store_true",
                   help="cenarios pequenos: os hosts do underlay sem arestas no overlay simplesmente nao correm")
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
