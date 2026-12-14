"""Estado dos nos para a demonstracao: tabela de rotas de um no e arvore ativa de uma stream.

- cada no responde "STATUS" (UDP, porta overlay + 100) com o seu estado em JSON (Node.estado());
- `ott.py rotas` e `ott.py arvore` consultam os nos e imprimem a tabela / a arvore;
- no terminal de um no, Enter (ou kill -USR1 <pid>) imprime a tabela desse no.

E so leitura: nao muda nada no protocolo.
"""
import asyncio
import json

DELTA_PORTA_ESTADO = 100      # porta de estado = porta do overlay + 100


def _ms(x):
    return "?" if x is None else f"{x:.1f}"


def formata_tabela(est):
    """Tabela de rotas de UM no (o que o professor quer ver: pai, destinos, custo, estado)."""
    L = [f"=== {est['no']}  [{est['estado']}] " + "=" * 40]
    viz = []
    for v in est["vizinhos"]:
        if not v["vivo"]:
            viz.append(f"{v['nome']}=" + ("CAIDO" if v.get("visto") else "sem contacto"))
        else:
            extra = ""
            if v.get("perda", 0) >= 0.005 or (v.get("srtt_ms") or 0) > 10:   # so quando ha algo a explicar
                extra = f"[rtt={_ms(v.get('srtt_ms'))}ms perda={v.get('perda', 0) * 100:.0f}%]"
            viz.append(f"{v['nome']}={_ms(v['custo_ms'])}ms{extra}" + ("(suspeito)" if v.get("suspeito") else ""))
    L.append("vizinhos (custo da ligacao): " + ("  ".join(viz) if viz else "-"))
    if not est["rotas"]:
        L.append("(sem rotas)")
    for r in est["rotas"]:
        if r["local"]:
            L.append(f"  {r['fluxo']:<10} SERVIDOR LOCAL  {r['estado']:<8} destinos={r['destinos']}  "
                     f"enviadas={r['enviadas']}")
            continue
        pai = r["origem"] if r["origem"] else "- (sem origem)"
        alt = ", ".join(f"{k}={_ms(c)}" for k, c in r["alternativas"].items()) or "-"
        cli = "  CLIENTE LOCAL" if r["cliente"] else ""
        L.append(f"  {r['fluxo']:<10} srv={r['servidor']}  {r['estado']:<8} pai={pai}  custo={_ms(r['custo'])}ms  "
                 f"destinos={r['destinos']}{cli}")
        L.append(f"  {'':<10} alternativas: {alt}   dados recebidas={r['recebidas']}")
    return "\n".join(L)


def formata_stats(nome, resumos):
    """Estatisticas de rececao (so visualizacao) de um cliente: o que CHEGOU ao player, por stream."""
    L = [f"=== {nome}: estatisticas de rececao (so desta sessao; 'stats reset' poe a zero) " + "=" * 8]
    if not resumos:
        L.append("  (este no ainda nao recebeu dados de nenhuma stream)")
    for r in resumos:
        L.append(f"  {r['fluxo']:<10} recebidos={r['recebidos']}  perdidos={r['perdidos']} ({r['perda_pct']:.2f}%)  "
                 f"duplicados={r['duplicados']}  fora-de-ordem={r['fora_ordem']}  "
                 f"maior intervalo={r['maior_intervalo']:.2f} s  ultimo pacote ha {_ms(r['sem_dados_ha'])} s"
                 + (f"  reinicios do servidor={r['reinicios']}" if r["reinicios"] else ""))
        if r["buracos"]:
            L.append(f"  {'':<10} buracos (ultimos): " + ", ".join(f"{d:.2f} s (video voltou a t={t:.0f})" for t, d in r["buracos"]))
    return "\n".join(L)


def formata_arvore(estados, stream=None, faltam=()):
    """Arvore ATIVA de cada stream, desenhada a partir do que cada no diz (destinos das rotas ativas)."""
    streams = sorted({r["fluxo"] for e in estados.values() for r in e["rotas"]}) if stream is None else [stream]
    saida = []
    for st in streams:
        rotas = {n: next((r for r in e["rotas"] if r["fluxo"] == st), None) for n, e in estados.items()}
        servidores = sorted(n for n, r in rotas.items() if r is not None and r["local"])
        saida.append(f"stream {st}: arvore ATIVA")
        if not servidores:
            saida.append("  (nenhum servidor desta stream respondeu)")
        vistos = set()

        def desenha(no, prefixo, ultimo, raiz=False, pai=None):
            r = rotas.get(no)
            marca = ""
            if r is not None and not r["local"]:
                marca = f"  custo {_ms(r['custo'])} ms"
                if r["cliente"]:
                    marca += "  (CLIENTE)"
                if pai is not None and r["origem"] != pai:
                    marca += f"  (!) este no aponta para {r['origem']}"
            if no not in estados:
                marca += "  (sem resposta)"
            if no in vistos:
                saida.append(f"{prefixo}{'' if raiz else ('`-- ' if ultimo else '|-- ')}{no}  (!) ciclo")
                return
            vistos.add(no)
            saida.append(f"{prefixo}{'' if raiz else ('`-- ' if ultimo else '|-- ')}{no}{marca}")
            filhos = sorted(r["destinos"]) if (r is not None and r["estado"] == "ATIVA") else []
            novo = prefixo + ("" if raiz else ("    " if ultimo else "|   "))
            for i, f in enumerate(filhos):
                desenha(f, novo, i == len(filhos) - 1, pai=no)

        for srv in servidores:
            desenha(srv, "", True, raiz=True)
        inativos = sorted(f"{n}<-{r['origem']}" for n, r in rotas.items()
                          if r is not None and not r["local"] and n not in vistos and r["origem"])
        if inativos:
            saida.append(f"  fora da arvore ativa (rota conhecida, inativa): {'  '.join(inativos)}")
        semorigem = sorted(n for n, r in rotas.items() if r is not None and not r["local"] and not r["origem"])
        if semorigem:
            saida.append(f"  sem origem (sem caminho para o servidor): {'  '.join(semorigem)}")
        saida.append("")
    if faltam:
        saida.append("sem resposta: " + ", ".join(sorted(faltam)))
    return "\n".join(saida).rstrip()


# ----------------------------------------------------------------- rede
class Servidor(asyncio.DatagramProtocol):
    """Responde 'STATUS' com o estado do no em JSON. Fora do protocolo overlay (outra porta)."""

    def __init__(self, logic):
        self.logic, self.transport = logic, None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data.strip() != b"STATUS":
            return
        try:
            self.transport.sendto(json.dumps(self.logic.estado()).encode("utf-8"), addr)
        except Exception:                     # nunca deixar o estado partir o no
            pass


class _Coleta(asyncio.DatagramProtocol):
    def __init__(self):
        self.resp = {}

    def datagram_received(self, data, addr):
        self.resp[addr[0]] = data


async def consulta(enderecos, timeout=0.8):
    """enderecos: {nome: (ip, porta_de_estado)}. Devolve ({nome: estado}, [nomes sem resposta])."""
    loop = asyncio.get_running_loop()
    coleta = _Coleta()
    tr, _ = await loop.create_datagram_endpoint(lambda: coleta, local_addr=("0.0.0.0", 0))
    try:
        for addr in enderecos.values():
            tr.sendto(b"STATUS", addr)
        for _ in range(int(timeout / 0.02)):
            if all(a[0] in coleta.resp for a in enderecos.values()):
                break
            await asyncio.sleep(0.02)
    finally:
        tr.close()
    estados, faltam = {}, []
    for nome, addr in enderecos.items():
        raw = coleta.resp.get(addr[0])
        try:
            estados[nome] = json.loads(raw.decode("utf-8"))
        except Exception:
            faltam.append(nome)
    return estados, faltam
