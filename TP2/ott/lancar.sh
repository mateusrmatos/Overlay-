#!/bin/bash
# Lancador dos nos da Figura 1 (cenario 3) no CORE.   uso:  lancar.sh NOME [flags extra]
#   ex.:  lancar.sh B --trace      lancar.sh S1      lancar.sh O2 --trace      lancar.sh C3
# O papel sai do nome: B = bootstrapper, S1/S2 = servidores, O* = intermedios, C* = clientes.
D=/home/core/Overlay-/TP2/ott
BOOT=${BOOT:-10.0.20.21:9000}
N=$1; shift
case "$N" in
  B)  exec python3 $D/ott.py bootstrap --topology $D/cenarios/fig1.json "$@" ;;
  S1) exec python3 $D/ott.py node --name S1 --boot $BOOT --serve video1 --keepalive "$@" ;;
  S2) exec python3 $D/ott.py node --name S2 --boot $BOOT --serve video3 --keepalive "$@" ;;
  C*) exec python3 $D/ott.py node --name "$N" --boot $BOOT --watch video1 --keepalive "$@" ;;
  O*) exec python3 $D/ott.py node --name "$N" --boot $BOOT --keepalive "$@" ;;
  *)  echo "nome desconhecido: $N (use B, S1, S2, O2.., C1..)"; exit 1 ;;
esac
