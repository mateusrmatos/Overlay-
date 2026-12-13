"""Executor de rede real (asyncio + UDP) - Marco 1, 2, Multi-stream & Consola Interativa.

Faz para o mundo real o que o sim.py faz para o mundo simulado: pega nas ACOES devolvidas
pelo nucleo (core.py) e executa-as com um socket UDP e com loop.call_later.
Nao contem logica de protocolo.

Um unico socket UDP por no, ligado a 0.0.0.0:porta. Todas as mensagens (incluindo DATA
injetados pelo FFmpeg) saem por ele, por isso a porta de origem e a porta de escuta e as
respostas voltam ao mesmo sitio.
"""
import asyncio
import signal
import sys
import time

from . import core, estado, wire


class Runtime(asyncio.DatagramProtocol):
    def __init__(self, logic, name, trace=False):
        self.logic, self.name, self.trace = logic, name, trace
        self.transport = None
        self.timers = {}
        self.t0 = time.monotonic()
        self.stop_event = None

    # --------------------------------------------------------------- relogio e log
    def now(self):
        return time.monotonic() - self.t0

    def say(self, text):
        print(f"{self.now():8.3f}s [{self.name}] {text}", flush=True)

    # --------------------------------------------------------------- asyncio
    def connection_made(self, transport):
        self.transport = transport
        self.run(self.logic.start(self.now()))

    def datagram_received(self, data, addr):
        if self.trace:
            try:
                t, mid, _ = wire.decode(data)
                self.say(f"<- {wire.nome_do_tipo(t)} id={mid} de {addr[0]}:{addr[1]}")
            except wire.WireError:
                self.say(f"<- lixo ({len(data)} B) de {addr[0]}:{addr[1]}")
        self.run(self.logic.on_packet(self.now(), addr, data))

    def error_received(self, exc):
        # ex.: ICMP "destino inalcancavel" - o UDP nao garante nada; a retransmissao trata disto
        if self.trace:
            self.say(f"erro de socket: {exc}")

    def _fire(self, key):
        self.timers.pop(key, None)
        self.run(self.logic.on_timer(self.now(), key))

    # --------------------------------------------------------------- acoes
    def run(self, acts):
        loop = asyncio.get_running_loop()
        for a in acts:
            if isinstance(a, core.Send):
                if self.trace:
                    try:
                        t, mid, _ = wire.decode(a.data)
                        self.say(f"-> {wire.nome_do_tipo(t)} id={mid} para {a.dst[0]}:{a.dst[1]}")
                    except wire.WireError:
                        pass
                self.transport.sendto(a.data, a.dst)
            elif isinstance(a, core.SetTimer):
                old = self.timers.pop(a.key, None)
                if old:
                    old.cancel()
                self.timers[a.key] = loop.call_later(a.delay, self._fire, a.key)
            elif isinstance(a, core.CancelTimer):
                h = self.timers.pop(a.key, None)
                if h:
                    h.cancel()
            elif isinstance(a, core.Log):
                self.say(a.text)


async def _instala_estado(logic, bind_ip, status_port):
    """Servidor UDP de estado (ott.py rotas/arvore) e kill -USR1 <pid> para ver a tabela de rotas."""
    loop = asyncio.get_running_loop()

    def mostra():
        print(estado.formata_tabela(logic.estado()), flush=True)

    try:
        await loop.create_datagram_endpoint(lambda: estado.Servidor(logic), local_addr=(bind_ip, status_port))
    except OSError as e:
        print(f"[aviso] sem servidor de estado na porta {status_port}: {e}", flush=True)
    try:
        loop.add_signal_handler(signal.SIGUSR1, mostra)
    except (NotImplementedError, RuntimeError, ValueError):
        pass


async def serve(logic, name, bind_ip, port, trace=False, on_ready=None, on_line=None, status_port=None):
    loop = asyncio.get_running_loop()
    rt = Runtime(logic, name, trace)
    rt.stop_event = asyncio.Event()
    transport, _ = await loop.create_datagram_endpoint(lambda: rt, local_addr=(bind_ip, port))
    stdin_fd = None
    try:
        if status_port and hasattr(logic, "estado"):
            await _instala_estado(logic, bind_ip, status_port)
        if on_ready is not None:
            await on_ready(rt)
        if on_line is not None and sys.stdin is not None and sys.stdin.isatty():
            try:
                fd = sys.stdin.fileno()

                def _on_stdin():
                    line = sys.stdin.readline()
                    if not line:
                        loop.remove_reader(fd)
                        return
                    cmd = line.strip()
                    if cmd:
                        try:
                            on_line(rt, cmd)
                        except Exception as e:
                            rt.say(f"erro no comando: {e}")

                loop.add_reader(fd, _on_stdin)
                stdin_fd = fd
            except (ValueError, OSError, NotImplementedError):
                stdin_fd = None
        await rt.stop_event.wait()            # corre ate Ctrl+C ou comando 'quit'
    finally:
        if stdin_fd is not None:
            try:
                loop.remove_reader(stdin_fd)
            except Exception:
                pass
        for h in rt.timers.values():
            h.cancel()
        rt.timers.clear()
        transport.close()
