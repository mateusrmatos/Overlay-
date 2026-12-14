#!/bin/bash
# Lancador dos nos da Figura 1 (cenario 3) no CORE.        uso:  lancar.sh NOME [flags extra]
#   ex.:  lancar.sh B --trace      lancar.sh S1      lancar.sh O2 --trace      lancar.sh C5
# O papel sai do nome: B = bootstrapper, S1/S2 = servidores, O* = intermedios, C* = clientes.
#
# Multi-stream (4 streams, 2 servidores):  S1 -> video1,video2     S2 -> video3,video4
#   C1: video1 video3    C2: video1 video2    C3: video1 video4    C4: video2 video3    C5: todas
#
# MODO=teste (por omissao): os servidores geram pacotes de teste; os clientes escrevem "DATA [..]" no terminal.
# MODO=video: ingestao FFmpeg (video.sh emitir) e player (video.sh ver). Portas por stream:
#   ingestao videoN -> 888N      player videoN -> 999N     (ex.: video2 -> 8882 / 9992)
# MODO=mjpeg (Estrategia 1 do guiao): os servidores leem o movie.Mjpeg do livro (media/movie.Mjpeg, 20 fps, em ciclo) e
#   enviam cada frame fragmentada; os clientes entregam os fragmentos em 999N e o leitor (video.sh ver videoN) remonta e mostra.
# Variaveis: D (pasta do ott), BOOT (IP:porta do bootstrapper), DRY=1 (so mostra o comando),
#   DI (intervalo entre DATA dos servidores em modo teste, s; omissao 0.1 = 10 pacotes/s, como na simulacao; DI=1 volta a 1/s),
#   TOPO=fig1_denso|cenario1_core|cenario2_core (so no B; omissao fig1), SO_S1=1 (cenarios 1 e 2: so ha o S1, C1 pede so video1).
D=${D:-/home/core/Overlay-/TP2/ott}
BOOT=${BOOT:-10.0.20.21:9000}
MODO=${MODO:-teste}
DI=${DI:-0.1}
N=$1; shift

serve_args() {   # streams que o servidor $1 anuncia
  local s
  for s in "$@"; do
    case "$MODO" in
      video) printf -- "--ingest %s:888%s " "$s" "${s#video}" ;;
      mjpeg) printf -- "--mjpeg %s:%s " "$s" "${FILME:-$D/media/movie.Mjpeg}" ;;
      *)     printf -- "--serve %s " "$s" ;;
    esac
  done
}
watch_args() {   # streams que o cliente quer
  local s
  for s in "$@"; do
    case "$MODO" in
      video|mjpeg) printf -- "--player %s:999%s " "$s" "${s#video}" ;;
      *)           printf -- "--watch %s " "$s" ;;
    esac
  done
}
case "$N" in
  B)  CMD="python3 $D/ott.py bootstrap --topology $D/cenarios/${TOPO:-fig1}.json" ;;
  S1) CMD="python3 $D/ott.py node --name S1 --boot $BOOT --keepalive --data-interval $DI $(serve_args video1 video2)" ;;
  S2) CMD="python3 $D/ott.py node --name S2 --boot $BOOT --keepalive --data-interval $DI $(serve_args video3 video4)" ;;
  C1) CMD="python3 $D/ott.py node --name C1 --boot $BOOT --keepalive --no-transit $(watch_args video1 $([ -z "$SO_S1" ] && echo video3))" ;;
  C2) CMD="python3 $D/ott.py node --name C2 --boot $BOOT --keepalive --no-transit $(watch_args video1 video2)" ;;
  C3) CMD="python3 $D/ott.py node --name C3 --boot $BOOT --keepalive --no-transit $(watch_args video1 video4)" ;;
  C4) CMD="python3 $D/ott.py node --name C4 --boot $BOOT --keepalive --no-transit $(watch_args video2 video3)" ;;
  C5) CMD="python3 $D/ott.py node --name C5 --boot $BOOT --keepalive --no-transit $(watch_args video1 video2 video3 video4)" ;;
  O*) CMD="python3 $D/ott.py node --name $N --boot $BOOT --keepalive" ;;
  *)  echo "nome desconhecido: $N (use B, S1, S2, O2.., C1..C5)"; exit 1 ;;
esac
if [ -n "$DRY" ]; then echo "$CMD $*"; exit 0; fi
exec $CMD "$@"
