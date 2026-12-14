"""Nucleo do protocolo (sans-I/O) - Marco 1, 2, Dados, Multi-stream & ABR Simplificado.

Ideia central: este modulo NAO abre sockets, NAO dorme, NAO le o relogio.
Recebe EVENTOS (arrancar, chegou um pacote, expirou um temporizador) e devolve ACOES
(enviar um datagrama, armar/cancelar um temporizador, escrever uma linha de log).

    eventos:  start(now) | on_packet(now, src, data) | on_timer(now, key)
    acoes:    Send(dst, data) | SetTimer(key, delay) | CancelTimer(key) | Log(text)
"""
from collections import namedtuple

from . import wire

# ------------------------------------------------------------------ acoes
Send = namedtuple("Send", "dst data")
SetTimer = namedtuple("SetTimer", "key delay")
CancelTimer = namedtuple("CancelTimer", "key")
Log = namedtuple("Log", "text")

# ------------------------------------------------------------------ parametros
REGISTER_RTO0, REGISTER_RTO_MAX, REGISTER_TRIES = 0.5, 4.0, 10
HELLO_RTO0, HELLO_RTO_MAX, HELLO_TRIES = 0.2, 4.0, 5
CTRL_RTO0, CTRL_RTO_MAX, CTRL_TRIES = 0.3, 1.5, 4     # retransmissao de ACTIVATE/DEACTIVATE
REJOIN_RTO0, REJOIN_RTO_MAX, REJOIN_TRIES = 0.5, 4.0, 6   # pedido ao bootstrapper numa morte catastrofica
REJOIN_COOLDOWN = 20.0         # s: depois de pedir, so volta a pedir passado este tempo
REJOIN_CONFIRM = 10.0          # s de silencio total antes de pedir ao bootstrapper; se o vizinho volta a dar sinal
                               # (latencia, nao morte) nunca se contacta o bootstrapper
MAX_PAYLOAD = 1400             # bytes maximos de payload por DATA: com os cabecalhos (~30 B) cabe nos 1500 B de MTU, sem fragmentacao IP

HELLO_INTERVAL, HELLO_DEAD_AFTER = 1.0, 3.0
RTT_ALPHA = 0.125
LOSS_ALPHA = 0.125             # media movel exponencial para perda de sondas HELLO
LOSS_DEADZONE = 0.02           # abaixo de 2% ignora ruido residual de perda
LOSS_PENALTY_MS = 200.0        # penalizacao aditiva (ms) para links locais com perda

# Flood periodico de rotas (Servidor -> Rede) e tempo de expiracao (3 periodos)
ADVERT_INTERVAL = 2.0
ROUTE_STALE_AFTER = 6.0

# Intervalo de emissao de pacotes DATA de teste quando uma stream local esta ATIVA
DATA_INTERVAL = 1.0

# Metrica dinamica baseada no atraso medido (SRTT em ms) + perda e margem de histerese (15%)
DEFAULT_LINK_COST_MS = 100.0   # custo temporario antes da primeira sonda medir o SRTT
MIN_LINK_COST_MS = 0.5         # piso minimo (evita custo 0 em ligacoes locais sem atraso)
ROUTE_HYSTERESIS = 0.15        # so troca de origem se a alternativa for >= 15% mais rapida
HIST_ABS_MS = 1.0               # ... E pelo menos 1 ms mais rapida (extra: com custos de ~1 ms o ruido de decimas de ms vencia os 15%)

# Extra ABR (Adaptive Bitrate por pares HD <-> SD no cliente)
ABR_WINDOW = 2.0               # janela de medicao de perda (s)
ABR_GRACE_S = 2.0              # periodo de estabilizacao apos troca de qualidade (s)
ABR_DOWN_LOSS = 0.10           # baixa HD -> SD se perda >= 10%
ABR_STALL_S = 2.5              # baixa HD -> SD se HD ficar sem pacotes 2.5s
ABR_UP_LOSS = 0.02             # SD tem de estar <= 2% de perda para contar como estavel
ABR_UP_WAIT0 = 15.0            # espera inicial em SD antes de tentar subir para HD (s)
ABR_UP_WAIT_MAX = 60.0         # teto do backoff exponencial de subida (s)
ABR_RESET_WAIT_S = 10.0        # tempo estavel em HD para repor backoff inicial (s)
ABR_MIN_PKTS = 10              # minimo de pacotes na janela para decidir

# estados do no
INIT, REGISTERING, JOINED, ORPHAN = "INIT", "REGISTERING", "JOINED", "ORPHAN"


def _seq_mais_recente(a, b):
    """True se o numero de sequencia de 16 bits `a` for mais recente do que `b`."""
    return 0 < ((a - b) & 0xFFFF) < 0x8000


class Pending:
    """Uma mensagem fiavel a aguardar confirmacao."""
    __slots__ = ("dst", "data", "tries", "rto", "rto_max", "max_tries", "kind", "peer")

    def __init__(self, dst, data, rto, rto_max, max_tries, kind, peer=None):
        self.dst, self.data = dst, data
        self.tries, self.rto, self.rto_max, self.max_tries = 1, rto, rto_max, max_tries
        self.kind, self.peer = kind, peer


class Vizinho:
    """O que um no sabe de um vizinho: so isto. Nunca o grafo completo."""
    __slots__ = ("name", "addr", "alive", "last_heard", "rtt", "srtt", "min_rtt", "loss",
                 "last_data", "gap", "last_probe", "suspeito", "suspeito_em", "bye")

    def __init__(self, name, addr):
        self.name, self.addr = name, addr
        self.alive, self.last_heard = False, None
        self.rtt = self.srtt = self.min_rtt = None
        self.loss = 0.0           # taxa de perda estimada nas sondas HELLO (0.0 a 1.0)
        self.last_data = None     # instante do ultimo DATA recebido deste vizinho
        self.gap = None           # media movel do intervalo entre DATA consecutivos
        self.last_probe = None    # instante do ultimo HELLO periodico enviado
        self.suspeito = False     # ja reencaminhamos as rotas por silencio de dados (sem o dar como morto)
        self.suspeito_em = None
        self.bye = False          # avisou que ia sair de proposito (BYE): saida certa, nao e so silencio

    def __repr__(self):
        return f"Vizinho({self.name}, {self.addr}, {'vivo' if self.alive else 'sem contacto'})"


class ABRRegra:
    """Estado local de adaptacao HD <-> SD para um canal no cliente (sem conhecimento global)."""
    __slots__ = (
        "hd", "sd", "atual", "win_start", "win_rx", "win_lost",
        "last_seq", "last_rx", "last_switch", "healthy_since",
        "upgrade_wait", "tentou_subir", "ultima_perda",
    )

    def __init__(self, hd, sd):
        self.hd = hd
        self.sd = sd
        self.atual = hd
        self.win_start = None
        self.win_rx = 0
        self.win_lost = 0
        self.last_seq = None
        self.last_rx = None
        self.last_switch = None
        self.healthy_since = None
        self.upgrade_wait = ABR_UP_WAIT0
        self.tentou_subir = False
        self.ultima_perda = 0.0

    def reset_janela(self, nova_stream, now):
        self.atual = nova_stream
        self.win_start = None
        self.win_rx = 0
        self.win_lost = 0
        self.last_seq = None
        self.last_rx = None
        self.last_switch = now
        self.healthy_since = None
        self.ultima_perda = 0.0


class Rota:
    """Entrada na tabela de encaminhamento para um fluxo (stream).
    Mantem a rota principal (origem, custo), caminhos alternativos e contadores de dados."""
    __slots__ = (
        "stream", "_server", "origem", "_custo", "fd", "seq", "last_updated",
        "destinos", "alternativas", "seq_por_srv", "local", "consumo_local",
        "frames_enviadas", "descartadas_tamanho", "frames_recebidas", "visto", "suspeita_de",
    )

    def __init__(self, stream, server, origem, custo, seq, now=0.0, local=False):
        self.stream = stream
        self._custo = custo
        self.fd = custo           # distancia viavel (DUAL): o menor custo que a rota teve; so desce
        self._server = server
        self.origem = origem
        self.seq = seq
        self.last_updated = now
        self.destinos = set()
        self.alternativas = {}    # vizinho -> (custo, seq, server)
        self.seq_por_srv = {}     # server -> (ultimo_seq, last_updated)
        if not local and server is not None and seq is not None:
            self.seq_por_srv[server] = (seq, now)
        self.local = local
        self.consumo_local = False
        self.frames_enviadas = 0
        self.descartadas_tamanho = 0
        self.frames_recebidas = 0
        self.visto = {}           # destino -> instante do ultimo ACTIVATE (soft state)
        self.suspeita_de = None   # origem atual sob suspeita (mantida: sem alternativa viavel)

    @property
    def custo(self):
        return self._custo

    @custo.setter
    def custo(self, v):
        # FD so desce. Quando a rota se perde (custo infinito) a FD MANTEM-SE: so recomeca quando um anuncio
        # fresco adota uma rota nova (atualizar_rota). Se recomecasse logo na perda, no mesmo instante qualquer
        # alternativa obsoleta (de um vizinho que afinal depende de nos) passava por "viavel" e formava-se um ciclo.
        self._custo = v
        self.fd = min(self.fd, v)

    @property
    def server(self):
        return self._server

    @server.setter
    def server(self, v):
        if v != getattr(self, "_server", None):
            self.fd = self._custo        # outra arvore (outro servidor): a distancia viavel recomeca
        self._server = v

    @property
    def origem_suspeita(self):
        return self.suspeita_de is not None and self.suspeita_de == self.origem

    @property
    def tem_montante(self):
        return self.local or self.origem is not None

    @property
    def tem_jusante(self):
        return self.consumo_local or len(self.destinos) > 0

    @property
    def ativa(self):
        """A rota esta ativa se temos fonte (origem ou local) e interessados (destinos ou cliente local)."""
        return self.tem_montante and self.tem_jusante

    def __repr__(self):
        est = "ATIVA" if self.ativa else ("INATIVA" if self.tem_montante else "SEM_ORIGEM")
        dsts = list(sorted(self.destinos))
        if self.consumo_local:
            dsts.append("LOCAL")
        dst_str = ",".join(dsts) or "-"
        orig_str = "LOCAL" if self.local else str(self.origem)
        c_str = f"{self.custo:.1f}" if self.custo != float("inf") else "inf"
        return (f"Rota(fluxo={self.stream}, srv={self.server}, origem={orig_str}, "
                f"custo={c_str}, destinos=[{dst_str}], estado={est})")


class EstatDados:
    """Estatisticas de RECECAO de uma stream, so num cliente (consumo local). So VISUALIZACAO: os contadores sao
    escritos quando chega um DATA entregue ao player e lidos pelo comando `stats`; nenhuma decisao do protocolo
    (rotas, failover, mensagens) olha para eles. Usam o numero de sequencia que o DATA ja traz; nao ha caminhos."""
    __slots__ = ("recebidos", "perdidos", "duplicados", "fora_ordem", "reinicios", "ultimo_seq", "ultimo_t",
                 "media", "maior_intervalo", "buracos", "faltam", "run_n", "run_prev", "run_t0")
    JANELA_REINICIO = 1000       # um seq muito atras do ultimo (e que nao faltava) = o servidor reiniciou
    MAX_FALTAM = 1024            # memoria limitada dos seq em falta (para contar chegadas fora de ordem)
    MAX_BURACOS = 5
    RUN_REINICIO = 10            # 10 "repetidos" seguidos e crescentes = o servidor reiniciou (seq a recomecar de 0)

    def __init__(self):
        self.zera()

    def zera(self):
        self.recebidos = self.perdidos = self.duplicados = self.fora_ordem = self.reinicios = 0
        self.ultimo_seq = self.ultimo_t = self.media = None
        self.maior_intervalo = 0.0
        self.buracos = []        # ultimos intervalos anormalmente longos: (instante em que o video voltou, duracao)
        self.faltam = set()
        self.run_n, self.run_prev, self.run_t0 = 0, None, None

    def nota(self, seq, now):
        if self.ultimo_seq is None:
            self.recebidos, self.ultimo_seq, self.ultimo_t = 1, seq, now
            return
        dt = now - self.ultimo_t
        if seq > self.ultimo_seq:
            falt = seq - self.ultimo_seq - 1
            if falt > 0:
                self.perdidos += falt
                self.faltam.update(range(max(self.ultimo_seq + 1, seq - self.MAX_FALTAM), seq))
        elif seq in self.faltam:                       # chegou atrasado um que dava como perdido
            self.faltam.discard(seq)
            self.perdidos -= 1
            self.fora_ordem += 1
            self.recebidos += 1
            return
        elif self.ultimo_seq - seq > self.JANELA_REINICIO:
            self.reinicios += 1                        # o servidor recomecou a numeracao
            self.faltam.clear()
        else:
            # seq ja visto. Um repetido isolado e duplicado; uma SEQUENCIA crescente de repetidos e um servidor que
            # reiniciou a numeracao (dentro da janela): reclassifica-os como recebidos.
            if self.run_prev is not None and seq == self.run_prev + 1:
                self.run_n += 1
            else:
                self.run_n, self.run_t0 = 1, now
            self.run_prev = seq
            if self.run_n < self.RUN_REINICIO:
                self.duplicados += 1
                return
            self.reinicios += 1
            self.faltam.clear()
            self.duplicados -= self.run_n - 1
            self.recebidos += self.run_n - 1
            dt = self.run_t0 - self.ultimo_t              # o silencio foi ate ao 1.o pacote da nova numeracao
        self.run_n, self.run_prev, self.run_t0 = 0, None, None
        self.recebidos += 1
        self.ultimo_seq, self.ultimo_t = seq, now
        self.maior_intervalo = max(self.maior_intervalo, dt)
        if self.media is not None and dt > max(0.25, 3.0 * self.media):
            self.buracos = (self.buracos + [(now, dt)])[-self.MAX_BURACOS:]
        else:
            self.media = dt if self.media is None else 0.9 * self.media + 0.1 * dt

    def resumo(self, stream, now):
        tot = self.recebidos + self.perdidos
        return {"fluxo": stream, "recebidos": self.recebidos, "perdidos": self.perdidos,
                "perda_pct": round(100.0 * self.perdidos / tot, 2) if tot else 0.0,
                "duplicados": self.duplicados, "fora_ordem": self.fora_ordem, "reinicios": self.reinicios,
                "maior_intervalo": round(self.maior_intervalo, 3),
                "buracos": [(round(t, 1), round(d, 2)) for t, d in self.buracos],
                "sem_dados_ha": None if self.ultimo_t is None else round(now - self.ultimo_t, 2)}


class Node:
    def __init__(self, name, boot_addr, hello_interval=HELLO_INTERVAL, dead_after=HELLO_DEAD_AFTER,
                 advert_interval=ADVERT_INTERVAL, route_stale_after=ROUTE_STALE_AFTER,
                 data_interval=DATA_INTERVAL, streams=(), watch=(), player_addr=None,
                 player_addrs=None, ingested_streams=(), abr_pairs=(),
                 metric="srtt", hysteresis=ROUTE_HYSTERESIS,
                 keepalive_dados=False, tick_interval=None, active_hello_interval=10.0,
                 refresh_interval=3.0, silence_factor=4.0, silence_min=0.5, silence_confirm=0.3,
                 no_transit=False, rejoin=True, rejoin_confirm=REJOIN_CONFIRM,
                 loss_aware=True, poison=True, hist_abs_ms=HIST_ABS_MS, rejoin_alargado=True):
        self.name = name
        self.boot_addr = tuple(boot_addr)
        self.hello_interval, self.dead_after = hello_interval, dead_after
        self.advert_interval = advert_interval
        self.route_stale_after = route_stale_after
        self.data_interval = data_interval
        # --- extra "dados como keepalive" (desligado = baseline, HELLO em todas as arestas)
        self.keepalive_dados = keepalive_dados
        self.active_hello_interval = active_hello_interval   # HELLO esparso nas arestas com dados
        self.refresh_interval = refresh_interval             # periodo do ACTIVATE (soft state)
        self.silence_factor, self.silence_min = silence_factor, silence_min
        self.silence_confirm = silence_confirm               # piso minimo para confirmacao HELLO
        if tick_interval is None:
            tick_interval = min(hello_interval, silence_min / 2) if keepalive_dados else hello_interval
        self._tick_period = tick_interval
        self._ultimo_refresh = 0.0
        self.player_addr = tuple(player_addr) if player_addr else None
        self.player_addrs = {s: tuple(addr) for s, addr in (player_addrs or {}).items()}
        self.ingested_streams = set(ingested_streams)
        self.metric = metric
        self.loss_aware = bool(loss_aware)   # False = metrica so com atraso (experiencia A/B: --sem-perda)
        self.hysteresis = hysteresis
        self.no_transit = bool(no_transit)
        self.rejoin = bool(rejoin)      # extra: morte catastrofica -> pede vizinhos novos ao bootstrapper
        self._rejoin_ultimo = None
        self.rejoin_confirm = rejoin_confirm
        self.poison = bool(poison)                # extra: ADVERT com custo infinito quando se perde o caminho
        self.hist_abs_ms = hist_abs_ms            # extra: margem absoluta (ms) da histerese
        self.rejoin_alargado = bool(rejoin_alargado)   # extra: REJOIN tambem com vizinhos vivos mas sem rota
        self._origem_vista = {}                   # stream -> origem ja comunicada pelo veneno inverso
        self._sem_rota_desde = None               # instante em que ficou sem rota para uma stream de que precisa
        self._sem_rota_pediu = False              # ja pediu vizinhos neste episodio (so uma vez)
        self._isolado_desde = None      # instante do ultimo sinal de vida quando ficamos sem vizinhos vivos
        self.saindo = False             # True depois do BYE: o no fica calado ate o processo terminar
        self.state = INIT
        self.vizinhos = {}        # nome -> Vizinho
        self.rotas = {}           # stream -> Rota (Tabela de Rotas)
        self.estat = {}           # stream -> EstatDados (so visualizacao: comando `stats` nos clientes)
        self.pending = {}         # msg_id -> Pending (mensagens fiaveis)
        self.probes = {}          # msg_id -> (nome, t_envio, vivo_no_envio): HELLO periodico
        self.desejadas = set(watch)  # streams que este no (cliente) quer consumir
        self.abr_regras = []      # lista de ABRRegra (extra ABR HD <-> SD)
        for hd, sd in abr_pairs:
            self.abr_regras.append(ABRRegra(hd, sd))
            self.desejadas.add(hd)
            self.desejadas.discard(sd)
        self._next_id = 1
        for s in streams:
            self.registar_stream_local(s)

    # ------------------------------------------------------------ estado (so leitura, para a demo)
    def estado(self):
        """Resumo do que este no sabe, em tipos simples (JSON): vizinhos e tabela de rotas."""
        inf = float("inf")
        viz = [{"nome": v.name, "vivo": v.alive, "suspeito": v.suspeito, "visto": v.last_heard is not None,
                "custo_ms": round(self.custo_ligacao(v.name), 2) if v.srtt else None,
                "srtt_ms": round(v.srtt * 1000.0, 2) if v.srtt else None,
                "perda": round(v.loss, 3)}
               for v in sorted(self.vizinhos.values(), key=lambda v: v.name)]
        rotas = [{"fluxo": r.stream, "servidor": r.server, "origem": r.origem,
                  "custo": None if r.custo == inf else round(r.custo, 2),
                  "estado": "ATIVA" if r.ativa else "INATIVA", "local": r.local,
                  "cliente": r.consumo_local, "destinos": sorted(r.destinos),
                  "alternativas": {k: round(t[0], 2) for k, t in sorted(r.alternativas.items())},
                  "seq": r.seq, "enviadas": r.frames_enviadas, "recebidas": r.frames_recebidas}
                 for r in sorted(self.rotas.values(), key=lambda r: r.stream)]
        return {"no": self.name, "estado": self.state, "vizinhos": viz, "rotas": rotas}

    def estatisticas(self, now):
        """Estatisticas de rececao das streams que este no consome (so leitura; para o comando `stats`)."""
        return [e.resumo(st, now) for st, e in sorted(self.estat.items())]

    def zera_estatisticas(self):
        for e in self.estat.values():
            e.zera()

    # ------------------------------------------------------------ utilitarios
    def _new_id(self):
        for _ in range(0x10000):
            mid = self._next_id
            self._next_id = self._next_id % 0xFFFF + 1
            if mid not in self.pending and mid not in self.probes:
                return mid
        raise RuntimeError("sem msg_id livres")

    def _vizinho_por_addr(self, src):
        """Identifica o Vizinho pelo IP de origem do pacote UDP."""
        ip = src[0]
        for v in self.vizinhos.values():
            if v.addr[0] == ip:
                return v
        return None

    def _player_para(self, stream):
        """Devolve o endereco UDP do player local para `stream` (especifico ou por omissao)."""
        return self.player_addrs.get(stream, self.player_addr)

    def _send(self, acts, dst, data):
        """Unico ponto por onde sai um datagrama. Depois de JOINED/ORPHAN, o bootstrapper so e contactado
        numa morte catastrofica (T_REJOIN); qualquer outra mensagem para la e um erro."""
        if (tuple(dst) == self.boot_addr and self.state in (JOINED, ORPHAN)
                and not (len(data) > 1 and data[1] == wire.T_REJOIN)):
            raise AssertionError(f"{self.name}: tentativa de contactar o bootstrapper depois do arranque")
        acts.append(Send(tuple(dst), data))

    def _send_reliable(self, acts, dst, msg_id, data, rto0, rto_max, max_tries, kind, peer=None):
        self.pending[msg_id] = Pending(tuple(dst), data, rto0, rto_max, max_tries, kind, peer)
        self._send(acts, dst, data)
        acts.append(SetTimer(("rtx", msg_id), rto0))

    def _settle(self, acts, msg_id):
        p = self.pending.pop(msg_id, None)
        if p is not None:
            acts.append(CancelTimer(("rtx", msg_id)))
        return p

    # ------------------------------------------------------------ eventos
    def start(self, now):
        acts = []
        self.state = REGISTERING
        mid = self._new_id()
        data = wire.enc_name_msg(wire.T_REGISTER, mid, self.name)
        acts.append(Log(f"a arrancar; REGISTER ao bootstrapper {self.boot_addr[0]}:{self.boot_addr[1]}"))
        self._send_reliable(acts, self.boot_addr, mid, data,
                            REGISTER_RTO0, REGISTER_RTO_MAX, REGISTER_TRIES, "REGISTER")
        return acts

    def on_packet(self, now, src, data):
        acts = []
        if self.saindo:
            return acts
        try:
            tipo, mid, payload = wire.decode(data)
            handler = {
                wire.T_NEIGHBOURS: self._on_neighbours,
                wire.T_HELLO: self._on_hello,
                wire.T_ACK: self._on_ack,
                wire.T_ADVERT: self._on_advert,
                wire.T_ACTIVATE: self._on_activate,
                wire.T_DEACTIVATE: self._on_deactivate,
                wire.T_DATA: self._on_data,
                wire.T_BYE: self._on_bye,
            }.get(tipo)
            if handler is None:
                acts.append(Log(f"ignorei {wire.nome_do_tipo(tipo)} de {src[0]} (tipo sem tratamento neste no)"))
            else:
                handler(acts, now, src, mid, payload)
        except wire.WireError as e:
            acts.append(Log(f"datagrama invalido de {src[0]}: {e}"))
        self._veneno_inverso(acts)
        return acts

    def on_timer(self, now, key):
        acts = []
        if self.saindo:
            return acts
        if key[0] == "rtx":
            self._on_rtx(acts, key[1])
        elif key[0] == "tick":
            self._on_tick(acts, now)
        elif key[0] == "advert":
            self._on_advert_timer(acts, now)
        elif key[0] == "data":
            self._on_data_timer(acts, now)
        self._veneno_inverso(acts)
        return acts

    # ------------------------------------------------------------ retransmissao
    def _on_rtx(self, acts, mid):
        p = self.pending.get(mid)
        if p is None:
            return
        if p.tries >= p.max_tries:
            del self.pending[mid]
            if p.kind == "REGISTER":
                self.state = ORPHAN
                acts.append(Log(f"REGISTER sem resposta apos {p.tries} tentativas: desisto"))
            elif p.kind == "REJOIN":
                acts.append(Log(f"REJOIN sem resposta do bootstrapper apos {p.tries} tentativas"))
            elif p.kind == "HELLO":
                acts.append(Log(f"{p.kind} para {p.peer} sem ACK apos {p.tries} tentativas "
                                f"(o vizinho pode ainda nao ter arrancado; continuo a sondar "
                                f"a cada {self.hello_interval:g}s)"))
            else:
                viz, st = p.peer
                acts.append(Log(f"{p.kind} [{st}] para {viz} sem ACK apos {p.tries} tentativas"))
            return
        p.tries += 1
        p.rto = min(p.rto * 2, p.rto_max)
        self._send(acts, p.dst, p.data)
        acts.append(SetTimer(("rtx", mid), p.rto))
        if p.kind == "HELLO":
            para = f" para {p.peer}"
        elif isinstance(p.peer, tuple):
            para = f" para {p.peer[0]} [{p.peer[1]}]"
        else:
            para = ""
        acts.append(Log(f"retransmito {p.kind} #{p.tries}{para} (proximo timeout {p.rto:.1f}s)"))

    # ------------------------------------------------------------ handlers Marco 1
    def _on_neighbours(self, acts, now, src, mid, payload):
        p = self._settle(acts, mid)
        if p is None:
            return
        if p.kind == "REJOIN":
            self._on_rejoin_reply(acts, now, wire.dec_neighbours(payload))
            return
        if self.state != REGISTERING:
            return
        entries = wire.dec_neighbours(payload)
        self.state = JOINED
        acts.append(Log("JOINED; vizinhos: " + (", ".join(f"{n}@{ip}" for n, ip, _ in entries) or "(nenhum)")))
        if not entries:
            acts.append(Log(f"AVISO: JOINED sem vizinhos. O bootstrapper conhece o nome {self.name!r}? "
                            f"Tem de ser igual ao do cenario, maiusculas incluidas."))
        for nome, ip, porta in entries:
            if nome in self.vizinhos:
                self.vizinhos[nome].addr = (ip, porta)
            else:
                self.vizinhos[nome] = Vizinho(nome, (ip, porta))
            hid = self._new_id()
            data = wire.enc_name_msg(wire.T_HELLO, hid, self.name)
            self._send_reliable(acts, (ip, porta), hid, data,
                                HELLO_RTO0, HELLO_RTO_MAX, HELLO_TRIES, "HELLO", peer=nome)
        acts.append(SetTimer(("tick",), self._tick_period))
        if any(r.local for r in self.rotas.values()):
            acts.append(SetTimer(("advert",), self.advert_interval))
            if self.data_interval and any(
                r.local and r.stream not in self.ingested_streams for r in self.rotas.values()
            ):
                acts.append(SetTimer(("data",), self.data_interval))

    def _on_hello(self, acts, now, src, mid, payload):
        nome = wire.dec_name_msg(payload)
        v = self.vizinhos.get(nome)
        # Ignora HELLO desviado pelo OSPF se o IP de origem nao coincidir com a ligacao direta
        if v is not None and v.addr[0] != src[0]:
            return
        acts.append(Send(tuple(src), wire.enc_ack(mid)))
        if v is None:
            v = self.vizinhos[nome] = Vizinho(nome, tuple(src))
        era_morto = not v.alive
        if era_morto:
            voltou = v.last_heard is not None
            v.alive = True
            acts.append(Log(f"HELLO de {nome} ({src[0]}): vizinho {'voltou' if voltou else 'vivo'}"))
        v.last_heard = now
        if era_morto:
            self._enviar_rotas_conhecidas_a(acts, v)

    def _on_ack(self, acts, now, src, mid, payload):
        sonda = self.probes.pop(mid, None)
        if sonda is not None:
            self._on_sonda_ack(acts, now, src, *sonda[:2])
            return
        p = self._settle(acts, mid)
        if p is None:
            return
        if p.kind == "HELLO":
            v = self.vizinhos[p.peer]
            if v.addr[0] != src[0]:
                return
            era_morto = not v.alive
            if era_morto:
                v.alive = True
                acts.append(Log(f"ACK de {p.peer} ({src[0]}): vizinho vivo ({p.tries} tentativa(s))"))
            v.last_heard = now
            if era_morto:
                self._enviar_rotas_conhecidas_a(acts, v)
        elif p.kind in ("ACTIVATE", "DEACTIVATE"):
            v = self._vizinho_por_addr(src)
            if v is not None:
                v.last_heard = now

    # ------------------------------------------------------------ handlers Marco 2 (Flood e Rotas)
    def _on_advert(self, acts, now, src, mid, payload):
        """Recebe um anuncio de rota (ADVERT), atualiza a tabela e propaga se melhorou (Flood controlado)."""
        stream, server, seq, cost = wire.dec_advert(payload)
        v = self._vizinho_por_addr(src)
        if v is None:
            return
        if not v.alive:
            v.alive = True
            acts.append(Log(f"ADVERT de {v.name} ({src[0]}): vizinho vivo"))
        v.last_heard = now

        if cost == float("inf"):                 # extra: o vizinho diz que ja nao tem caminho
            self._on_advert_infinito(acts, now, v, stream, server, seq)
            return

        melhorou = self.atualizar_rota(acts, stream, server, v.name, cost, seq, now=now)
        if stream in self.desejadas:
            self.pedir_stream(acts, stream)
        if melhorou:
            self._propagar_advert(acts, self.rotas[stream], exceto=v.name)

    def _on_advert_infinito(self, acts, now, v, stream, server, seq):
        """Extra (ADVERT com custo infinito): o vizinho `v` perdeu o caminho para (stream, server) e di-lo logo, em vez
        de ficar calado. Larga-se a alternativa `v` e, se `v` era a origem, faz-se o failover ja, sem esperar pelos
        temporizadores (suspeita 1 s, CAIU 3 s, rota expira 6 s). Nao desfaz uma rota mais recente: ignora-se se ja
        temos de `v` um anuncio com seq mais recente. So se fala de custo (numero), nunca de caminhos."""
        r = self.rotas.get(stream)
        if r is None or r.local or server == self.name:
            return
        alt = r.alternativas.get(v.name)
        if alt is not None and alt[2] == server and not _seq_mais_recente(alt[1], seq):
            del r.alternativas[v.name]
        if r.origem != v.name or r.server != server:
            return
        if r.seq is not None and _seq_mais_recente(r.seq, seq):
            return
        tinha_jusante = r.tem_jusante
        acts.append(Log(f"{v.name} anunciou custo infinito para {stream} (ja nao tem caminho): reencaminho ja"))
        self._failover_rota(acts, r, v.name, now, motivo=" [custo infinito]")
        if tinha_jusante and r.origem is not None:
            self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, v.name, stream)

    def _veneno_inverso(self, acts):
        """Extra (veneno inverso): quando este no passa a depender de um vizinho X para uma stream, diz-lhe logo custo
        infinito para ela. Assim X apaga a alternativa 'este no' (obsoleta: agora ate depende dele) e nunca a escolhe
        num failover, o que de outra forma deixava dois ou tres nos escolherem-se uns aos outros (ciclo de rotas
        fantasma) quando o servidor fica isolado. Uma so mensagem por mudanca de origem."""
        if not self.poison or self.no_transit:
            return
        for r in self.rotas.values():
            o = r.origem if (not r.local and r.custo != float("inf")) else None
            if o == self._origem_vista.get(r.stream):
                continue
            self._origem_vista[r.stream] = o
            v = self.vizinhos.get(o) if o is not None else None
            if v is not None and v.alive and r.server is not None and r.seq is not None:
                self._send(acts, v.addr, wire.enc_advert(self._new_id(), r.stream, r.server, r.seq, float("inf")))

    def _envenenar(self, acts, r):
        """Extra: este no perdeu o caminho para (stream, server): anuncia custo infinito aos vizinhos vivos para
        que larguem ja esta rota (e a propaguem ao seu lado se tambem ficarem sem alternativa)."""
        if not self.poison or self.no_transit or r.server is None or r.seq is None:
            return
        for v in self.vizinhos.values():
            if v.alive:
                self._send(acts, v.addr, wire.enc_advert(self._new_id(), r.stream, r.server, r.seq, float("inf")))

    def _on_activate(self, acts, now, src, mid, payload):
        """Recebe pedido de ativacao de um vizinho a jusante e confirma com ACK (idempotente)."""
        stream = wire.dec_stream_msg(payload)
        v = self._vizinho_por_addr(src)
        if v is None:
            return
        acts.append(Send(tuple(src), wire.enc_ack(mid)))
        v.last_heard = now
        r = self.rotas.get(stream)
        if r is not None and v.name in r.destinos:
            r.visto[v.name] = now          # refresh ou retransmissao: renova o prazo do destino
            return
        self.adicionar_destino_rota(acts, stream, v.name)
        if r is not None:
            r.visto[v.name] = now

    def _on_deactivate(self, acts, now, src, mid, payload):
        """Recebe cancelamento de stream de um vizinho a jusante e confirma com ACK (idempotente)."""
        stream = wire.dec_stream_msg(payload)
        v = self._vizinho_por_addr(src)
        if v is None:
            return
        acts.append(Send(tuple(src), wire.enc_ack(mid)))
        v.last_heard = now
        self.remover_destino_rota(acts, stream, v.name)

    def _on_advert_timer(self, acts, now):
        """Disparo periodico no Servidor: incrementa seq e inunda ADVERT de todas as streams locais."""
        locais = [r for r in self.rotas.values() if r.local]
        if not locais:
            return
        acts.append(SetTimer(("advert",), self.advert_interval))
        for r in locais:
            r.seq = ((r.seq or 0) + 1) & 0xFFFF
            if r.seq == 0:
                r.seq = 1
            r.last_updated = now
            self._propagar_advert(acts, r, exceto=None)

    def _propagar_advert(self, acts, r, exceto=None):
        """Inundacao controlada (Split Horizon): envia ADVERT com o custo deste no a todos os
        vizinhos vivos, exceto a quem enviou (`exceto`), a propria origem atual e ao servidor."""
        if self.no_transit and not r.local:
            return
        if not r.tem_montante or r.seq is None or r.custo == float("inf"):
            return
        for v in self.vizinhos.values():
            if not v.alive or v.name == exceto or v.name == r.origem or v.name == r.server:
                continue
            mid = self._new_id()
            self._send(acts, v.addr, wire.enc_advert(mid, r.stream, r.server, r.seq, r.custo))

    def _enviar_rotas_conhecidas_a(self, acts, v):
        """Quando um vizinho fica vivo, envia-lhe imediatamente as rotas validas conhecidas."""
        for r in self.rotas.values():
            if self.no_transit and not r.local:   # cliente (ponta): nunca anuncia rotas alheias, nem a vizinhos novos
                continue
            if not r.tem_montante or r.custo == float("inf") or v.name == r.origem or v.name == r.server:
                continue
            if r.local and (r.seq is None or r.seq == 0):
                r.seq = 1
            if r.seq is not None:
                mid = self._new_id()
                self._send(acts, v.addr, wire.enc_advert(mid, r.stream, r.server, r.seq, r.custo))

    # ------------------------------------------------------------ Plano de Dados (T_DATA)
    def _on_data_timer(self, acts, now):
        """Emite pacotes DATA periodicos apenas para streams locais ATIVAS sem ingestao externa."""
        locais = [r for r in self.rotas.values() if r.local and r.stream not in self.ingested_streams]
        if not locais or not self.data_interval:
            return
        acts.append(SetTimer(("data",), self.data_interval))
        for r in locais:
            if r.ativa:
                self.enviar_dados(acts, r.stream)

    def enviar_dados(self, acts, stream, payload=None):
        """Envia um pacote de dados da stream local para todos os destinos ativos.
        Devolve True se enviou/entregou, ou False se a rota estiver inativa."""
        r = self.rotas.get(stream)
        if r is None or not r.local or not r.ativa:
            return False
        if payload is not None and len(payload) > MAX_PAYLOAD:
            r.descartadas_tamanho += 1
            if r.descartadas_tamanho == 1:
                acts.append(Log(f"DATA [{stream}]: datagrama de {len(payload)} B > {MAX_PAYLOAD} B descartado "
                                f"(o IP fragmentaria-o); use 'ffmpeg ... ?pkt_size=1316'"))
            return False
        r.frames_enviadas += 1
        frame_seq = r.frames_enviadas
        if payload is None:
            payload = f"{self.name}:{stream}:frame={frame_seq}".encode("ascii")
        for dst_nome in sorted(r.destinos):
            v = self.vizinhos.get(dst_nome)
            if v is not None and v.alive:
                mid = self._new_id()
                self._send(acts, v.addr, wire.enc_data(mid, stream, frame_seq, payload))
        if r.consumo_local:
            r.frames_recebidas += 1
            p_addr = self._player_para(stream)
            if p_addr is not None:
                acts.append(Send(p_addr, payload))
        return True

    def _on_data(self, acts, now, src, mid, payload):
        """Recebe um pacote T_DATA, valida a origem (RPF) e replica para os destinos ativos."""
        stream, frame_seq, body = wire.dec_data(payload)
        v = self._vizinho_por_addr(src)
        if v is None:
            return
        v.last_heard = now
        self._nota_dados(v, now)
        r = self.rotas.get(stream)

        # RPF: se nao temos rota ativa ou veio de quem nao e a origem atual, descarta e poda o ramo
        if r is None or r.local or not r.ativa or v.name != r.origem:
            self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, v.name, stream, fiavel=False)
            return

        r.frames_recebidas += 1

        # Reencaminhamento Multicast para todos os vizinhos a jusante que pediram a stream
        for dst_nome in sorted(r.destinos):
            if dst_nome == v.name:
                continue
            viz_dst = self.vizinhos.get(dst_nome)
            if viz_dst is not None and viz_dst.alive:
                f_mid = self._new_id()
                self._send(acts, viz_dst.addr, wire.enc_data(f_mid, stream, frame_seq, body))

        # Entrega ao cliente local (encaminha o payload puro para o player da respetiva stream)
        if r.consumo_local:
            self.estat.setdefault(stream, EstatDados()).nota(frame_seq, now)     # so visualizacao
            if self.abr_regras:
                self._abr_nota_frame(stream, frame_seq, now)
            p_addr = self._player_para(stream)
            if p_addr is not None:
                acts.append(Send(p_addr, body))
            if p_addr is None or r.frames_recebidas % 25 == 1:
                acts.append(Log(f"DATA [{stream}] frame #{frame_seq} recebida via {v.name} "
                                f"({len(body)}B, total={r.frames_recebidas})"))

    # ------------------------------------------------------------ extra: ABR Simplificado (HD <-> SD)
    def configurar_abr(self, acts, hd, sd, player_addr=None):
        """Ativa adaptacao automatica HD <-> SD para este cliente."""
        self.remover_abr(hd)
        self.remover_abr(sd)
        if player_addr is not None:
            self.player_addrs[hd] = tuple(player_addr)
            self.player_addrs[sd] = tuple(player_addr)
        elif hd in self.player_addrs:
            self.player_addrs[sd] = self.player_addrs[hd]
        elif sd in self.player_addrs:
            self.player_addrs[hd] = self.player_addrs[sd]
        regra = ABRRegra(hd, sd)
        self.abr_regras.append(regra)
        self.deixar_stream(acts, sd)
        self.pedir_stream(acts, hd)
        acts.append(Log(f"ABR ativo: {hd} <-> {sd} (a iniciar em {hd})"))
        return regra

    def remover_abr(self, stream=None):
        """Remove a regra ABR que contenha `stream` (ou todas se `stream` for None)."""
        antes = len(self.abr_regras)
        if stream is None:
            self.abr_regras.clear()
        else:
            self.abr_regras = [r for r in self.abr_regras if stream not in (r.hd, r.sd)]
        return antes - len(self.abr_regras)

    def _abr_nota_frame(self, stream, frame_seq, now):
        """Atualiza contadores locais da janela ABR com base apenas no frame_seq recebido."""
        for regra in self.abr_regras:
            if regra.atual != stream:
                continue
            regra.last_rx = now
            if regra.last_switch is not None and (now - regra.last_switch) < ABR_GRACE_S:
                regra.last_seq = frame_seq
                regra.win_start = now
                regra.win_rx = 0
                regra.win_lost = 0
                continue
            if regra.win_start is None:
                regra.win_start = now
            if regra.last_seq is not None:
                if frame_seq > regra.last_seq:
                    salto = frame_seq - regra.last_seq - 1
                    if salto < 5000:
                        regra.win_lost += salto
                    regra.last_seq = frame_seq
                elif regra.last_seq - frame_seq > 1000:
                    # Reinicio ou troca de servidor: re-sincroniza sem falso pico de perda
                    regra.last_seq = frame_seq
            else:
                regra.last_seq = frame_seq
            regra.win_rx += 1

    def _abr_trocar(self, acts, regra, destino, now, motivo):
        anterior = regra.atual
        if anterior == destino:
            return
        if destino not in self.player_addrs and anterior in self.player_addrs:
            self.player_addrs[destino] = self.player_addrs[anterior]
        if destino == regra.sd:
            # Se falhou pouco depois de tentar subir para HD, aplica backoff exponencial
            if (regra.tentou_subir and regra.last_switch is not None
                    and (now - regra.last_switch) < ABR_RESET_WAIT_S):
                regra.upgrade_wait = min(ABR_UP_WAIT_MAX, regra.upgrade_wait * 2.0)
            regra.tentou_subir = False
        else:
            regra.tentou_subir = True

        acts.append(Log(f"ABR [{regra.hd}<->{regra.sd}]: {anterior} -> {destino} ({motivo})"))
        self.deixar_stream(acts, anterior)
        self.pedir_stream(acts, destino)
        regra.reset_janela(destino, now)

    def _abr_avaliar(self, acts, now):
        """Avalia periodicamente as regras ABR no cliente (chamado a cada tick)."""
        for regra in self.abr_regras:
            r_atual = self.rotas.get(regra.atual)
            if r_atual is None or not r_atual.consumo_local:
                continue
            if regra.last_switch is not None and (now - regra.last_switch) < ABR_GRACE_S:
                continue

            if regra.atual == regra.hd:
                r_sd = self.rotas.get(regra.sd)
                if r_sd is None or not r_sd.tem_montante:
                    continue

                # Paragem total em HD (apos ja ter recebido dados ou apos tentativa de subida)
                sem_dados_pos_rx = (regra.last_rx is not None and (now - regra.last_rx) >= ABR_STALL_S)
                sem_dados_pos_up = (
                    regra.last_rx is None and regra.last_switch is not None
                    and (now - regra.last_switch) >= ABR_GRACE_S + ABR_STALL_S
                )
                if sem_dados_pos_rx or sem_dados_pos_up:
                    self._abr_trocar(acts, regra, regra.sd, now, "sem pacotes em HD (stall)")
                    continue

                if regra.win_start is not None and (now - regra.win_start) >= ABR_WINDOW:
                    total = regra.win_rx + regra.win_lost
                    if total >= ABR_MIN_PKTS:
                        perda = regra.win_lost / total
                        regra.ultima_perda = perda
                        if perda >= ABR_DOWN_LOSS:
                            self._abr_trocar(
                                acts, regra, regra.sd, now,
                                f"perda {perda * 100:.1f}% >= {ABR_DOWN_LOSS * 100:.0f}%"
                            )
                            continue
                        if regra.healthy_since is None:
                            regra.healthy_since = now
                        elif (now - regra.healthy_since) >= ABR_RESET_WAIT_S:
                            regra.upgrade_wait = ABR_UP_WAIT0
                    regra.win_start = now
                    regra.win_rx = 0
                    regra.win_lost = 0
            else:
                r_hd = self.rotas.get(regra.hd)
                hd_disponivel = r_hd is not None and r_hd.tem_montante
                if regra.win_start is not None and (now - regra.win_start) >= ABR_WINDOW:
                    total = regra.win_rx + regra.win_lost
                    if total >= ABR_MIN_PKTS:
                        perda = regra.win_lost / total
                        regra.ultima_perda = perda
                        if perda <= ABR_UP_LOSS:
                            if regra.healthy_since is None:
                                regra.healthy_since = now
                        else:
                            regra.healthy_since = None
                    regra.win_start = now
                    regra.win_rx = 0
                    regra.win_lost = 0

                if (hd_disponivel and regra.healthy_since is not None
                        and (now - regra.healthy_since) >= regra.upgrade_wait):
                    self._abr_trocar(
                        acts, regra, regra.hd, now,
                        f"{regra.sd} estavel ha {now - regra.healthy_since:.0f}s (subida para HD)"
                    )

    # ------------------------------------------------------------ monitorizacao dos vizinhos
    def _probe_timeout(self, v):
        """Prazo a partir do qual uma sonda HELLO e considerada perdida (adaptativo ao SRTT)."""
        if v is None or v.srtt is None:
            return min(self.dead_after, 2.0)
        return min(self.dead_after, max(2.0, 2.5 * v.srtt))

    def _on_tick(self, acts, now):
        acts.append(SetTimer(("tick",), self._tick_period))
        # Sondas HELLO sem resposta dentro do prazo contam como amostra de perda na ligacao
        novas_probes = {}
        for m, (nome, t_envio, vivo_no_envio) in self.probes.items():
            v = self.vizinhos.get(nome)
            if now - t_envio >= self._probe_timeout(v):
                # so e perda se o vizinho estava vivo quando a sonda saiu: sondas enviadas a um vizinho
                # morto (ou ainda a arrancar) expiravam DEPOIS do regresso e inflacionavam a perda (~25 s)
                if v is not None and v.alive and vivo_no_envio:
                    v.loss = (1.0 - LOSS_ALPHA) * v.loss + LOSS_ALPHA * 1.0
            else:
                novas_probes[m] = (nome, t_envio, vivo_no_envio)
        self.probes = novas_probes

        for v in self.vizinhos.values():
            if v.suspeito and v.last_heard is not None and v.last_heard > v.suspeito_em:
                v.suspeito = False
                for r in self.rotas.values():
                    if r.suspeita_de == v.name:
                        r.suspeita_de = None
                acts.append(Log(f"vizinho {v.name} voltou a dar sinal (estava so lento ou sem dados; nao tinha caido)"))
            if v.alive and v.last_heard is not None and now - v.last_heard > self._limite_silencio(v):
                self._vizinho_caiu(acts, now, v)
            elif v.alive and not v.suspeito and v.last_heard is not None:
                lim = self._limite_reencaminho(v)
                if lim is not None and now - v.last_heard > lim:
                    self._reencaminhar_suave(acts, now, v)
            if any(p.kind == "HELLO" and p.peer == v.name for p in self.pending.values()):
                continue
            if self.keepalive_dados and not self._deve_sondar(v, now):
                continue                    # aresta com dados: o proprio video prova que esta viva
            v.last_probe = now
            mid = self._new_id()
            self.probes[mid] = (v.name, now, v.alive)
            self._send(acts, v.addr, wire.enc_name_msg(wire.T_HELLO, mid, self.name))
        # soft state do ACTIVATE (sempre, nao so com o extra): um ACTIVATE perdido repete-se e um
        # DEACTIVATE perdido deixa o destino expirar, por isso nunca ficam ramos ativos por engano
        self._refrescar_ativacoes(acts, now)
        self._expirar_destinos(acts, now)
        self._expirar_rotas(acts, now)
        self._verifica_catastrofe(acts, now)        # isolado e o bootstrapper nao respondeu: volta a pedir
        self._verifica_sem_rota(acts, now)
        if self.abr_regras:
            self._abr_avaliar(acts, now)

    # ------------------------------------------------------------ extra: dados como keepalive
    def _nota_dados(self, v, now):
        """Aprende o ritmo dos dados deste vizinho (media movel do intervalo entre pacotes)."""
        if v.last_data is not None:
            g = now - v.last_data
            v.gap = g if v.gap is None else 0.8 * v.gap + 0.2 * min(g, 4 * v.gap)
        v.last_data = now

    def _papeis(self, v):
        """(montante, jusante): v e a nossa origem numa rota ativa / v e destino de uma rota ativa."""
        montante = jusante = False
        for r in self.rotas.values():
            if not r.ativa:
                continue
            if not r.local and r.origem == v.name:
                montante = True
            if v.name in r.destinos:
                jusante = True
        return montante, jusante

    def _confirm_para(self, v):
        """Prazo de confirmacao do HELLO sob suspeita de silencio, escalado pelo SRTT."""
        if v.srtt is None:
            return self.silence_confirm
        return min(self.dead_after * 0.6, max(self.silence_confirm, 3.0 * v.srtt))

    def _suspeita_dados(self, v):
        """Silencio de dados a partir do qual SUSPEITAMOS do vizinho a montante."""
        if not self.keepalive_dados:
            return None
        montante, _ = self._papeis(v)
        if montante and v.gap is not None:
            confirm = self._confirm_para(v)
            return min(self.dead_after - confirm,
                       max(self.silence_min, self.silence_factor * v.gap))
        return None

    def _limite_reencaminho(self, v):
        """Silencio de dados (mais o prazo do HELLO de confirmacao sem ACK) a partir do qual
        REENCAMINHAMOS as rotas que dependem de v. Nao o damos como morto: um aumento de latencia
        (ex.: 1 s numa ligacao) tambem cala os dados durante esse tempo sem o vizinho ter caido."""
        susp = self._suspeita_dados(v)
        return None if susp is None else susp + self._confirm_para(v)

    def _limite_silencio(self, v):
        """Silencio a partir do qual o vizinho e dado como CAIDO. Baseline: dead_after.
        Com o extra, a aresta de que dependemos (montante) continua a ser dada como caida so ao fim
        de dead_after: a recuperacao rapida e o reencaminhamento (_limite_reencaminho), nao a morte.
        Se so lhe enviamos dados, o prazo e o do soft state (3 refrescos)."""
        if not self.keepalive_dados:
            return self.dead_after
        montante, jusante = self._papeis(v)
        if jusante and not montante:
            return max(self.dead_after, 3 * self.refresh_interval)
        return self.dead_after

    def _deve_sondar(self, v, now):
        """HELLO periodico: todos os hello_interval nas arestas sem dados; esparso nas ativas."""
        if v.last_probe is None:
            return True
        susp = self._suspeita_dados(v)
        if susp is not None and v.last_heard is not None and now - v.last_heard > susp:
            confirm = self._confirm_para(v)
            return now - v.last_probe >= confirm / 2 - 1e-9
        montante, jusante = self._papeis(v)
        com_dados = (montante and v.last_data is not None
                     and now - v.last_data <= self._limite_silencio(v))
        com_dados = com_dados or (jusante and not montante)
        intervalo = self.active_hello_interval if com_dados else self.hello_interval
        return now - v.last_probe >= intervalo - 1e-9

    def _refrescar_ativacoes(self, acts, now):
        """Soft state: repete o ACTIVATE a montante enquanto a rota esta ativa."""
        if now - self._ultimo_refresh < self.refresh_interval:
            return
        self._ultimo_refresh = now
        for r in self.rotas.values():
            if r.ativa and not r.local and r.origem is not None:
                self._enviar_controlo_rota(acts, wire.T_ACTIVATE, r.origem, r.stream, fiavel=False)

    def _expirar_destinos(self, acts, now):
        """Soft state: um destino que deixou de renovar o ACTIVATE durante 3 periodos e apagado."""
        limite = 3 * self.refresh_interval
        for r in self.rotas.values():
            for d in sorted(r.destinos):
                desde = r.visto.get(d)
                if desde is not None and now - desde > limite:
                    acts.append(Log(f"destino {d} da rota {r.stream} expirou (sem refresh ha {now - desde:.1f}s)"))
                    self.remover_destino_rota(acts, r.stream, d)

    def _on_sonda_ack(self, acts, now, src, nome, t_envio):
        v = self.vizinhos.get(nome)
        if v is None or v.addr[0] != src[0]:
            return
        v.rtt = now - t_envio
        v.srtt = v.rtt if v.srtt is None else (1.0 - RTT_ALPHA) * v.srtt + RTT_ALPHA * v.rtt
        v.min_rtt = v.rtt if v.min_rtt is None else min(v.min_rtt, v.rtt)
        v.loss = (1.0 - LOSS_ALPHA) * v.loss
        era_morto = not v.alive
        if era_morto:
            voltou = v.last_heard is not None
            v.alive = True
            acts.append(Log(f"ACK de {nome} ({src[0]}): vizinho {'voltou' if voltou else 'vivo'}"))
        v.last_heard = now
        if era_morto:
            self._enviar_rotas_conhecidas_a(acts, v)

    # ------------------------------------------------------------ extra: saida ordenada (BYE)
    def despedir(self, now):
        """Chamado pelo comando `quit`: avisa os vizinhos vivos de que vamos sair, para eles reencaminharem
        logo em vez de esperarem os 3 s de silencio. UDP: cada BYE vai duas vezes (se ambos se perderem, a
        deteção normal por silencio trata do resto). Ctrl+C NAO passa por aqui: continua a ser uma 'morte'."""
        acts = [Log("a sair de proposito: aviso os vizinhos (BYE)")]
        self.saindo = True        # a partir daqui nada sai deste no (nem HELLO nem ACK): senao o vizinho dava-o como vivo
        for v in self.vizinhos.values():
            if v.alive:
                for _ in range(2):
                    mid = self._new_id()
                    self._send(acts, v.addr, wire.enc_name_msg(wire.T_BYE, mid, self.name))
        return acts

    def _on_bye(self, acts, now, src, mid, payload):
        """Um vizinho avisou que sai: tratamos como CAIU, mas logo e com a certeza de que nao e latencia."""
        nome = wire.dec_name_msg(payload)
        v = self._vizinho_por_addr(src)
        if v is None or v.name != nome or not v.alive:      # desconhecido, nome trocado ou ja dado como caido
            return
        acts.append(Log(f"vizinho {v.name} avisou que vai sair (BYE): reencaminho ja"))
        self._vizinho_caiu(acts, now, v, bye=True)

    def _vizinho_caiu(self, acts, now, v, bye=False):
        if not bye:
            acts.append(Log(f"vizinho {v.name} CAIU (sem sinal ha {now - v.last_heard:.1f}s)"))
        v.bye = bye
        v.alive = False
        v.suspeito = False        # ja nao e "suspeito": e CAIDO (evita "nao tinha caido" quando regressar)
        v.rtt = v.srtt = v.min_rtt = None
        v.loss = 0.0
        v.last_data = v.gap = None
        # Cancela comandos de controlo pendentes para este vizinho morto
        for old_mid in [m for m, p in self.pending.items()
                        if p.kind in ("ACTIVATE", "DEACTIVATE") and p.peer[0] == v.name]:
            self._settle(acts, old_mid)
        self._remover_vizinho_das_rotas(acts, v.name, now)
        self._verifica_catastrofe(acts, now)

    # ------------------------------------------------------------ extra: morte catastrofica
    def _verifica_catastrofe(self, acts, now):
        """Morte catastrofica: este no ainda precisa de streams (tem interessados a jusante) mas ficou
        SEM NENHUM vizinho vivo, logo sem caminho possivel. E o unico momento, para alem do arranque, em
        que o bootstrapper volta a ser usado: pede-lhe vizinhos novos (uma vez; sem estado la)."""
        if any(v.alive for v in self.vizinhos.values()):
            self._isolado_desde = None             # algum vizinho deu sinal: ja nao estamos isolados
            return
        if not self.rejoin or self.state != JOINED:
            return
        if not any((not r.local) and r.tem_jusante and r.origem is None for r in self.rotas.values()):
            return
        # Confirmacao: so e morte catastrofica se o silencio total durar rejoin_confirm segundos. Um salto de
        # latencia calaria os vizinhos 3 s (dead_after) mas eles voltam: nao vale a pena incomodar o bootstrapper.
        # Excecao: se TODOS os vizinhos se despediram (BYE), a saida e certa, nao pode ser latencia: sem espera.
        espera = 0.0 if all(v.bye for v in self.vizinhos.values()) else self.rejoin_confirm
        if self._isolado_desde is None:
            self._isolado_desde = max((v.last_heard for v in self.vizinhos.values() if v.last_heard is not None),
                                      default=now)
            if espera:
                acts.append(Log(f"sem nenhum vizinho vivo: espero {self.rejoin_confirm:.0f} s de silencio total antes "
                                f"de pedir ao bootstrapper (pode ser so latencia)"))
            else:
                acts.append(Log("sem nenhum vizinho vivo e todos se despediram (BYE): saida certa, sem espera"))
        if now - self._isolado_desde < espera:
            return
        if any(p.kind == "REJOIN" for p in self.pending.values()):
            return
        if self._rejoin_ultimo is not None and now - self._rejoin_ultimo < REJOIN_COOLDOWN:
            return
        self._rejoin_ultimo = now
        mortos = sorted(self.vizinhos)
        mid = self._new_id()
        acts.append(Log(f"MORTE CATASTROFICA: sem nenhum vizinho vivo ({', '.join(mortos)}) e ainda preciso de "
                        f"streams; peco vizinhos novos ao bootstrapper"))
        self._send_reliable(acts, self.boot_addr, mid, wire.enc_rejoin(mid, self.name, mortos),
                            REJOIN_RTO0, REJOIN_RTO_MAX, REJOIN_TRIES, "REJOIN")

    def _verifica_sem_rota(self, acts, now):
        """Extra (REJOIN alargado): ha vizinhos vivos mas NENHUM deles da caminho para uma stream de que este no
        precisa (tem interessados a jusante) ha mais de `rejoin_confirm` s, e ja ha vizinhos mortos: pede vizinhos
        novos ao bootstrapper, UMA vez por episodio. Mesma mensagem (REJOIN) e mesma resposta do isolamento total;
        o bootstrapper continua sem estado e sem saber de rotas. Se o no estiver totalmente isolado, trata-o
        _verifica_catastrofe. `rejoin=False` (--sem-rejoin) desliga as duas formas."""
        if not self.rejoin or not self.rejoin_alargado or self.state != JOINED:
            return
        faltam = [r for r in self.rotas.values() if (not r.local) and r.tem_jusante and r.origem is None]
        if not faltam:
            self._sem_rota_desde = None
            self._sem_rota_pediu = False
            return
        if self._sem_rota_desde is None:
            self._sem_rota_desde = now
        if self._sem_rota_pediu or now - self._sem_rota_desde < self.rejoin_confirm:
            return
        mortos = sorted(n for n, v in self.vizinhos.items() if not v.alive)
        if not mortos or not any(v.alive for v in self.vizinhos.values()):
            return
        if any(p.kind == "REJOIN" for p in self.pending.values()):
            return
        if self._rejoin_ultimo is not None and now - self._rejoin_ultimo < REJOIN_COOLDOWN:
            return
        self._rejoin_ultimo = now
        self._sem_rota_pediu = True
        mid = self._new_id()
        acts.append(Log(f"SEM ROTA ha {now - self._sem_rota_desde:.0f} s para {', '.join(sorted(r.stream for r in faltam))} "
                        f"(vizinhos vivos sem caminho; mortos: {', '.join(mortos)}); peco vizinhos novos ao bootstrapper"))
        self._send_reliable(acts, self.boot_addr, mid, wire.enc_rejoin(mid, self.name, mortos),
                            REJOIN_RTO0, REJOIN_RTO_MAX, REJOIN_TRIES, "REJOIN")

    def _on_rejoin_reply(self, acts, now, entries):
        novos = [(n, ip, port) for n, ip, port in entries if n not in self.vizinhos or not self.vizinhos[n].alive]
        acts.append(Log("bootstrapper sugeriu: " + (", ".join(f"{n}@{ip}" for n, ip, _ in entries) or "(nada)")))
        for nome, ip, porta in novos:
            if nome in self.vizinhos:
                self.vizinhos[nome].addr = (ip, porta)
            else:
                self.vizinhos[nome] = Vizinho(nome, (ip, porta))
            hid = self._new_id()
            data = wire.enc_name_msg(wire.T_HELLO, hid, self.name)
            self._send_reliable(acts, (ip, porta), hid, data,
                                HELLO_RTO0, HELLO_RTO_MAX, HELLO_TRIES, "HELLO", peer=nome)

    # ------------------------------------------------------------ tabela de rotas
    def custo_ligacao(self, nome_vizinho):
        if self.metric == "hops":
            return 1.0
        v = self.vizinhos.get(nome_vizinho)
        if v is None or v.srtt is None:
            return DEFAULT_LINK_COST_MS
        # v.srtt esta em segundos (ida e volta); dividimos por 2 para atraso unidirecional em ms
        base_ms = max(MIN_LINK_COST_MS, v.srtt * 500.0)
        if not self.loss_aware or v.loss < LOSS_DEADZONE:
            return base_ms
        # Metrica composta: atraso escalado por ETX + penalizacao aditiva de perda
        fator = 1.0 / max(0.05, 1.0 - v.loss)
        return base_ms * fator + LOSS_PENALTY_MS * v.loss

    def _melhor_com_histerese(self, novo_custo, custo_atual):
        """Evita oscilacoes por ruido: a nova rota tem de ser melhor pelo menos na margem relativa (15%) E na absoluta (ms)."""
        if custo_atual == float("inf"):
            return True
        return novo_custo < custo_atual * (1.0 - self.hysteresis) and (custo_atual - novo_custo) >= self.hist_abs_ms

    def _srv_fresco(self, r, srv, now):
        info = r.seq_por_srv.get(srv)
        if info is None:
            return False
        if self.route_stale_after is None:
            return True
        return (now - info[1]) <= self.route_stale_after

    def _enviar_controlo_rota(self, acts, tipo, nome_vizinho, stream, fiavel=True):
        if nome_vizinho is None:
            return
        v = self.vizinhos.get(nome_vizinho)
        if v is None:
            return
        # Cancela ACTIVATE/DEACTIVATE anterior pendente para o mesmo (vizinho, stream)
        alvo = (nome_vizinho, stream)
        for old_mid in [m for m, p in self.pending.items()
                        if p.kind in ("ACTIVATE", "DEACTIVATE") and p.peer == alvo]:
            self._settle(acts, old_mid)
        mid = self._new_id()
        pkt = wire.enc_stream_msg(tipo, mid, stream)
        if fiavel:
            kind = "ACTIVATE" if tipo == wire.T_ACTIVATE else "DEACTIVATE"
            self._send_reliable(acts, v.addr, mid, pkt,
                                CTRL_RTO0, CTRL_RTO_MAX, CTRL_TRIES, kind, peer=alvo)
        else:
            self._send(acts, v.addr, pkt)

    def registar_stream_local(self, stream):
        r = self.rotas.get(stream)
        if r is None:
            r = self.rotas[stream] = Rota(stream, self.name, None, 0.0, 0, local=True)
        else:
            r.local = True
            r.server = self.name
            r.origem = None
            r.custo = 0.0
        return r

    def pedir_stream(self, acts, stream):
        self.desejadas.add(stream)
        r = self.rotas.get(stream)
        if r is None or not r.tem_montante:
            return False
        estava_ativa = r.ativa
        r.consumo_local = True
        if not estava_ativa and r.ativa and not r.local:
            acts.append(Log(f"rota {stream} passou a ATIVA (consumo local via {r.origem})"))
            self._enviar_controlo_rota(acts, wire.T_ACTIVATE, r.origem, stream)
        return not estava_ativa and r.ativa

    def deixar_stream(self, acts, stream):
        self.desejadas.discard(stream)
        r = self.rotas.get(stream)
        if r is None or not r.consumo_local:
            return False
        estava_ativa = r.ativa
        r.consumo_local = False
        if estava_ativa and not r.ativa and not r.local:
            acts.append(Log(f"rota {stream} passou a INATIVA (fim de consumo local)"))
            self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, r.origem, stream)
        return estava_ativa and not r.ativa

    def _promover_melhor_alternativa(self, acts, r, now, motivo):
        """Verifica se alguma alternativa viva e fresca bate a origem atual (com histerese)."""
        candidatas = {}
        for v, (c, s, srv) in r.alternativas.items():
            if v not in self.vizinhos or not self.vizinhos[v].alive or c == float("inf"):
                continue
            fresca = (srv == r.server and s == r.seq) or (srv != r.server and self._srv_fresco(r, srv, now))
            if fresca and self._melhor_com_histerese(c, r.custo):
                candidatas[v] = (c, s, srv)
        if not candidatas:
            return False
        origem_antiga = r.origem
        melhor_v = min(candidatas, key=lambda v: candidatas[v][0])
        if origem_antiga is not None and r.custo != float("inf"):
            r.alternativas[origem_antiga] = (r.custo, r.seq, r.server)
        c, s, srv = r.alternativas.pop(melhor_v)
        r.origem, r.custo, r.seq, r.server = melhor_v, c, s, srv
        if srv in r.seq_por_srv:
            r.last_updated = r.seq_por_srv[srv][1]
        acts.append(Log(f"{motivo} na rota {r.stream}: {origem_antiga} -> {r.origem} "
                        f"(srv={r.server}, {r.custo:.1f}ms)"))
        return True

    def atualizar_rota(self, acts, stream, server, vizinho_origem, custo_anunciado, seq, now=0.0):
        if vizinho_origem not in self.vizinhos or server == self.name or custo_anunciado == float("inf"):
            return False

        novo_custo = custo_anunciado + self.custo_ligacao(vizinho_origem)
        r = self.rotas.get(stream)

        # Caso 1: Fluxo totalmente novo para este no
        if r is None:
            r = self.rotas[stream] = Rota(stream, server, vizinho_origem, novo_custo, seq, now=now)
            acts.append(Log(f"rota criada: {r}"))
            return True

        if r.local:
            return False

        # Caso 2: Anuncio de OUTRO servidor (ex.: S2 enquanto usamos S1) -> valida seq proprio desse servidor
        if r.server != server:
            srv_info = r.seq_por_srv.get(server)
            if srv_info is not None:
                last_seq = srv_info[0]
                if seq != last_seq and not _seq_mais_recente(seq, last_seq):
                    return False
                if _seq_mais_recente(seq, last_seq) or seq == last_seq:
                    r.seq_por_srv[server] = (seq, now)
            else:
                r.seq_por_srv[server] = (seq, now)

            eh_mesma_origem = (vizinho_origem == r.origem)
            melhor_alternativa = (r.origem is None) or (r.origem_suspeita and vizinho_origem != r.origem) \
                or self._melhor_com_histerese(novo_custo, r.custo)

            if eh_mesma_origem or melhor_alternativa:
                origem_antiga = r.origem
                tinha_jusante = r.tem_jusante
                if not eh_mesma_origem and origem_antiga is not None and r.custo != float("inf"):
                    r.alternativas[origem_antiga] = (r.custo, r.seq, r.server)
                r.alternativas.pop(vizinho_origem, None)
                r.server = server
                r.seq = seq
                r.last_updated = now
                r.origem = vizinho_origem
                r.custo = novo_custo
                if eh_mesma_origem:
                    self._promover_melhor_alternativa(acts, r, now, f"troca apos mudanca de srv (seq={seq})")
                acts.append(Log(f"troca de servidor (seq={seq}): {r}"))
                if tinha_jusante and r.origem != origem_antiga:
                    self._enviar_controlo_rota(acts, wire.T_ACTIVATE, r.origem, stream)
                    if origem_antiga is not None:
                        self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, origem_antiga, stream)
                return True

            antigo = r.alternativas.get(vizinho_origem)
            if (antigo is None or (antigo[2] == server and (antigo[1] != seq or novo_custo < antigo[0]))
                    or novo_custo < antigo[0]):
                r.alternativas[vizinho_origem] = (novo_custo, seq, server)
            return False

        # Caso 3: Anuncio do MESMO servidor ativo (r.server == server)
        seq_novo = r.seq is None or _seq_mais_recente(seq, r.seq)
        seq_igual = r.seq is not None and seq == r.seq

        if not seq_novo and not seq_igual:
            return False

        # Atualiza registo de frescura deste servidor
        srv_info = r.seq_por_srv.get(server)
        if srv_info is None or seq == srv_info[0] or _seq_mais_recente(seq, srv_info[0]):
            r.seq_por_srv[server] = (seq, now)

        # Caso 3a: Nova ronda de anuncio do servidor (seq mais recente)
        if seq_novo:
            eh_mesma_origem = (vizinho_origem == r.origem)
            melhor_alternativa = (r.origem is None) or (r.origem_suspeita and vizinho_origem != r.origem) \
                or self._melhor_com_histerese(novo_custo, r.custo)
            if not (eh_mesma_origem or melhor_alternativa):
                r.alternativas[vizinho_origem] = (novo_custo, seq, server)
                return False

            origem_antiga = r.origem
            custo_antigo = r.custo
            tinha_jusante = r.tem_jusante
            # Limpa alternativas obsoletas deste servidor, preservando alternativas frescas de outros servidores
            r.alternativas = {
                v: (c, s, srv) for v, (c, s, srv) in r.alternativas.items()
                if (srv == server and s is not None and (s == seq or _seq_mais_recente(s, seq)))
                or (srv != server and self._srv_fresco(r, srv, now))
            }
            if not eh_mesma_origem and origem_antiga is not None and r.custo != float("inf"):
                r.alternativas[origem_antiga] = (r.custo, r.seq, r.server)
            r.alternativas.pop(vizinho_origem, None)
            r.server = server
            r.seq = seq
            r.last_updated = now
            r.origem = vizinho_origem
            r.custo = novo_custo
            if origem_antiga is None:
                r.fd = novo_custo              # rota perdida e recuperada por anuncio fresco: FD recomeca

            if eh_mesma_origem:
                self._promover_melhor_alternativa(acts, r, now, f"soft failover por degradacao (seq={seq})")

            # So regista quando ha algo a dizer (origem nova ou custo que mudou a serio): uma linha por cada
            # ADVERT periodico (cada 2 s, em cada no) escondia os acontecimentos importantes.
            if (r.origem != origem_antiga or custo_antigo == float("inf") or r.custo == float("inf")
                    or abs(r.custo - custo_antigo) >= max(1.0, 0.25 * custo_antigo)):
                if origem_antiga == r.origem:
                    orig = f"origem {r.origem} (mantida)"
                else:
                    orig = f"origem {origem_antiga if origem_antiga is not None else '(nenhuma)'} -> {r.origem}"
                dsts = sorted(r.destinos) + (["LOCAL"] if r.consumo_local else [])
                acts.append(Log(f"rota {stream}: {orig}, custo {custo_antigo:.1f} -> {r.custo:.1f} ms "
                                f"(seq={seq}); {'ATIVA' if r.ativa else 'INATIVA'}, destinos: {','.join(dsts) or '-'}"))
            if tinha_jusante and r.origem != origem_antiga:
                self._enviar_controlo_rota(acts, wire.T_ACTIVATE, r.origem, stream)
                if origem_antiga is not None:
                    self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, origem_antiga, stream)
            return True

        # Caso 3b: Mesmo seq (anuncio que chegou por outro caminho na mesma inundacao)
        if vizinho_origem == r.origem:
            r.last_updated = now
            if novo_custo < r.custo:
                r.custo = novo_custo
                return True
            return False

        if r.origem is None or self._melhor_com_histerese(novo_custo, r.custo):
            origem_antiga = r.origem
            tinha_jusante = r.tem_jusante
            if origem_antiga is not None and r.custo != float("inf"):
                r.alternativas[origem_antiga] = (r.custo, r.seq, r.server)
            r.origem = vizinho_origem
            r.custo = novo_custo
            r.last_updated = now
            if origem_antiga is None:
                r.fd = novo_custo
            r.alternativas.pop(vizinho_origem, None)
            acts.append(Log(f"melhor rota encontrada para {stream} via {vizinho_origem} (custo {novo_custo:.1f})"))
            if tinha_jusante and vizinho_origem != origem_antiga:
                self._enviar_controlo_rota(acts, wire.T_ACTIVATE, vizinho_origem, stream)
                if origem_antiga is not None:
                    self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, origem_antiga, stream)
            return True

        # Caminho mais longo ou dentro da margem de histerese -> guarda-se como alternativa
        antigo = r.alternativas.get(vizinho_origem)
        if antigo is None or (antigo[2] == server and (antigo[1] != seq or novo_custo < antigo[0])) or novo_custo < antigo[0]:
            r.alternativas[vizinho_origem] = (novo_custo, seq, server)
        return False

    def adicionar_destino_rota(self, acts, stream, vizinho_destino):
        r = self.rotas.get(stream)
        if r is None:
            return False
        estava_ativa = r.ativa
        r.destinos.add(vizinho_destino)
        ativou_agora = not estava_ativa and r.ativa
        if ativou_agora:
            acts.append(Log(f"rota {stream} passou a ATIVA -> destinos: {sorted(r.destinos)}"))
            if not r.local:
                self._enviar_controlo_rota(acts, wire.T_ACTIVATE, r.origem, stream)
        else:
            acts.append(Log(f"rota {stream} adicionou destino {vizinho_destino} -> destinos: {sorted(r.destinos)}"))
        return ativou_agora

    def remover_destino_rota(self, acts, stream, vizinho_destino):
        r = self.rotas.get(stream)
        if r is None or vizinho_destino not in r.destinos:
            return False
        estava_ativa = r.ativa
        r.destinos.discard(vizinho_destino)
        r.visto.pop(vizinho_destino, None)
        desativou_agora = estava_ativa and not r.ativa
        if desativou_agora:
            acts.append(Log(f"rota {stream} passou a INATIVA (sem clientes)"))
            if not r.local:
                self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, r.origem, stream)
        return desativou_agora

    def _remover_vizinho_das_rotas(self, acts, nome_viz, now=0.0):
        for r in self.rotas.values():
            r.alternativas.pop(nome_viz, None)
            if nome_viz in r.destinos:
                self.remover_destino_rota(acts, r.stream, nome_viz)

            if r.origem == nome_viz:
                self._failover_rota(acts, r, nome_viz, now)

    def _failover_rota(self, acts, r, perdida, now, motivo="", manter_sem_alternativa=False):
        """A origem `perdida` de r deixou de servir: muda para uma alternativa VIAVEL ou fica sem origem."""
        tinha_jusante = r.tem_jusante
        # distancia viavel (DUAL): so vale um vizinho cuja distancia anunciada seja MENOR do que o menor custo que
        # esta rota ja teve; com o custo atual (ruidoso) dois nos podiam escolher-se um ao outro (ciclo)
        dist_viavel = min(r.fd, r.custo)
        validas = {}
        for v, (c, s, srv) in r.alternativas.items():
            if v not in self.vizinhos or not self.vizinhos[v].alive or c == float("inf"):
                continue
            if srv == r.server:
                # condicao de viabilidade (DUAL): evita ciclos dentro da mesma arvore
                if (c - self.custo_ligacao(v)) < dist_viavel:
                    validas[v] = (c, s, srv)
            elif self._srv_fresco(r, srv, now):
                # arvore independente de outro servidor (failover imediato S1 -> S2)
                validas[v] = (c, s, srv)
        if validas:
            melhor_v = min(validas, key=lambda v: validas[v][0])
            c, s, srv = r.alternativas.pop(melhor_v)
            r.origem, r.custo, r.seq, r.server = melhor_v, c, s, srv
            if srv in r.seq_por_srv:
                r.last_updated = r.seq_por_srv[srv][1]
            acts.append(Log(f"failover da rota {r.stream}: nova origem {r.origem} "
                            f"(srv={r.server}, custo {r.custo:.1f}){motivo}"))
            if tinha_jusante:
                self._enviar_controlo_rota(acts, wire.T_ACTIVATE, r.origem, r.stream)
            return True
        if manter_sem_alternativa:
            # so SUSPEITAMOS de `perdida` (pode ser latencia): sem alternativa viavel nao largamos a
            # origem, senao os DATA que ainda chegam eram descartados (RPF) e o ramo era podado
            r.suspeita_de = perdida
            acts.append(Log(f"rota {r.stream}: {perdida} suspeito mas sem alternativa viavel; mantenho-o como "
                            f"origem (aceito logo um anuncio mais recente de outro vizinho){motivo}"))
            return False
        tinha_rota = r.custo != float("inf")
        r.origem, r.custo = None, float("inf")
        acts.append(Log(f"rota {r.stream} perdeu a origem {perdida} e nao tem alternativas!{motivo}"))
        if tinha_rota:
            self._envenenar(acts, r)
        return False

    def _reencaminhar_suave(self, acts, now, v):
        """Extra: os dados calaram-se e o HELLO de confirmacao nao foi respondido a tempo. Reencaminha
        as rotas que dependem de v, mas NAO o da como morto (continua vivo ate dead_after): se era so
        latencia alta, volta a dar sinal e nada de grave aconteceu."""
        v.suspeito, v.suspeito_em = True, now
        acts.append(Log(f"vizinho {v.name} sem dados e sem ACK ha {now - v.last_heard:.1f}s: "
                        f"reencaminho as rotas que dependem dele (so dado como caido ao fim de {self.dead_after:.0f}s)"))
        for r in self.rotas.values():
            if not r.local and r.origem == v.name and r.ativa:
                tinha_jusante = r.tem_jusante
                if self._failover_rota(acts, r, v.name, now, motivo=" [suspeita]", manter_sem_alternativa=True) and tinha_jusante:
                    self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, v.name, r.stream)

    def _expirar_rotas(self, acts, now):
        if self.route_stale_after is None:
            return
        for r in self.rotas.values():
            if r.local:
                continue
            # Expira registos de servidores que deixaram de anunciar
            expirados = [srv for srv, (_, ts) in r.seq_por_srv.items()
                         if now - ts > self.route_stale_after]
            if expirados:
                exp_set = set(expirados)
                for srv in expirados:
                    del r.seq_por_srv[srv]
                r.alternativas = {v: tup for v, tup in r.alternativas.items() if tup[2] not in exp_set}

            if r.seq is None or now - r.last_updated <= self.route_stale_after:
                continue

            # Servidor principal expirou: se ja existir alternativa fresca de outro servidor, promove na hora
            validas = {
                v: tup for v, tup in r.alternativas.items()
                if v in self.vizinhos and self.vizinhos[v].alive
                and tup[0] != float("inf") and self._srv_fresco(r, tup[2], now)
                # mesma arvore (mesmo servidor): so alternativas viaveis (DUAL), senao podiamos
                # escolher um vizinho que recebe o fluxo atraves de nos (ciclo)
                and (tup[2] != r.server or (tup[0] - self.custo_ligacao(v)) < r.fd)
            }
            if validas:
                origem_antiga = r.origem
                tinha_jusante = r.tem_jusante
                melhor_v = min(validas, key=lambda v: validas[v][0])
                c, s, srv = r.alternativas.pop(melhor_v)
                r.origem, r.custo, r.seq, r.server = melhor_v, c, s, srv
                r.last_updated = r.seq_por_srv[srv][1]
                acts.append(Log(f"rota {r.stream} expirou; failover imediato para srv={srv} "
                                f"via {melhor_v} ({c:.1f}ms)"))
                if tinha_jusante and melhor_v != origem_antiga:
                    self._enviar_controlo_rota(acts, wire.T_ACTIVATE, melhor_v, r.stream)
                    if origem_antiga is not None:
                        self._enviar_controlo_rota(acts, wire.T_DEACTIVATE, origem_antiga, r.stream)
                self._propagar_advert(acts, r, exceto=melhor_v)
            else:
                if r.custo != float("inf"):
                    self._envenenar(acts, r)
                r.seq = None
                r.alternativas.clear()
                r.origem, r.custo = None, float("inf")
                acts.append(Log(f"rota {r.stream} expirou por falta de anuncios (pronta para re-sincronizar seq)"))


class Bootstrapper:
    """Servidor de arranque, SEM ESTADO por no: so le uma tabela estatica (nome -> vizinhos)
    e responde a cada REGISTER."""

    def __init__(self, tabela, no_transit=()):
        self.tabela = tabela
        self.no_transit = frozenset(no_transit)      # configuracao estatica: nos de ponta (clientes)

    def start(self, now):
        return [Log(f"bootstrapper pronto; conhece {len(self.tabela)} no(s)")]

    def _sugere(self, nome, mortos):
        """Morte catastrofica de `nome`: sugere os vizinhos dos vizinhos mortos (so a tabela estatica;
        nada fica guardado). Exclui o proprio, os mortos, os que ja eram seus vizinhos, os nos de ponta
        (clientes, --no-transit: nunca anunciam nem reencaminham, logo nao servem de caminho) e as folhas
        (nos com um so vizinho)."""
        proprios = {n for n, _, _ in self.tabela.get(nome, [])}
        out, vistos = [], set()
        for m in mortos:
            for n, ip, porta in self.tabela.get(m, []):
                if n == nome or n in mortos or n in proprios or n in vistos or n in self.no_transit:
                    continue
                if len(self.tabela.get(n, [])) < 2:
                    continue
                vistos.add(n)
                out.append((n, ip, porta))
        return out

    def on_timer(self, now, key):
        return []

    def on_packet(self, now, src, data):
        acts = []
        try:
            tipo, mid, payload = wire.decode(data)
            if tipo == wire.T_REJOIN:
                nome, mortos = wire.dec_rejoin(payload)
                lista = self._sugere(nome, mortos)
                acts.append(Log(f"REJOIN de {nome} ({src[0]}); mortos: {', '.join(mortos) or '-'}; "
                                f"sugiro: {', '.join(n for n, _, _ in lista) or '(nada)'}"))
                acts.append(Send(tuple(src), wire.enc_neighbours(mid, lista)))
                return acts
            if tipo != wire.T_REGISTER:
                acts.append(Log(f"ignorei {wire.nome_do_tipo(tipo)} de {src[0]}"))
                return acts
            nome = wire.dec_name_msg(payload)
        except wire.WireError as e:
            acts.append(Log(f"datagrama invalido de {src[0]}: {e}"))
            return acts
        lista = self.tabela.get(nome)
        if lista is None:
            acts.append(Log(f"REGISTER de no desconhecido {nome!r} ({src[0]}): lista vazia; "
                            f"nomes conhecidos: {', '.join(sorted(self.tabela))}"))
            lista = []
        else:
            acts.append(Log(f"REGISTER de {nome} ({src[0]}): {len(lista)} vizinho(s)"))
        acts.append(Send(tuple(src), wire.enc_neighbours(mid, lista)))
        return acts
