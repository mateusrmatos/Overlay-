#!/bin/sh
# netem.sh - poe latencia (e jitter) so no trafego deste no PARA um vizinho, para testar o overlay no CORE.
#
#   ./netem.sh O7 500          atrasa 500 ms o que ESTE no envia ao O7   (nome ou IP do vizinho)
#   ./netem.sh O7 500 50       idem, com jitter de 50 ms
#   ./netem.sh O7 perda 20     descarta 20% dos pacotes que ESTE no envia ao O7 (sem atraso)
#   ./netem.sh O7 limpar       remove o atraso / a perda
#   ./netem.sh ver             mostra as regras ativas
#
# O atraso e so num sentido (o que sai deste no). Para atrasar a ligacao O2-O7 nos dois sentidos,
# corre-se o comando no terminal do O2 (destino O7) e no do O7 (destino O2); com um so lado o RTT sobe
# o valor indicado, e o custo da ligacao (srtt/2) sobe metade.
# Um destino de cada vez por no: para mudar o valor, volta-se a correr o comando.
# DRY=1 ./netem.sh O7 500    mostra os comandos sem os executar.

ip_de() {
    case "$1" in
        S1) echo 10.0.20.20 ;;  B)  echo 10.0.20.21 ;;  O2) echo 10.0.24.20 ;;  O3) echo 10.0.25.20 ;;
        O5) echo 10.0.21.20 ;;  O6) echo 10.0.22.20 ;;  O7) echo 10.0.23.20 ;;  S2) echo 10.0.16.20 ;;
        C3) echo 10.0.16.21 ;;  C1) echo 10.0.18.20 ;;  C2) echo 10.0.19.20 ;;  C4) echo 10.0.17.20 ;;
        C5) echo 10.0.17.21 ;;  *)  echo "$1" ;;
    esac
}
run() { if [ -n "$DRY" ]; then echo "$@"; else "$@"; fi; }
uso() { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }

if [ "$1" = ver ]; then
    for i in $(ls /sys/class/net | grep -v '^lo$'); do echo "== $i"; tc qdisc show dev "$i"; done
    exit 0
fi
[ -n "$1" ] && [ -n "$2" ] || uso

DEST=$(ip_de "$1"); ACAO="$2"; JIT="$3"
IF=$(ip -o route get "$DEST" 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -1)
[ -n "$IF" ] || IF=${IFACE:-eth0}

if [ "$ACAO" = limpar ]; then
    run tc qdisc del dev "$IF" root 2>/dev/null
    echo "atraso removido em $IF"
    exit 0
fi

run tc qdisc del dev "$IF" root 2>/dev/null
run tc qdisc add dev "$IF" root handle 1: prio bands 3 priomap 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0
if [ "$ACAO" = perda ]; then
    [ -n "$JIT" ] || uso
    run tc qdisc add dev "$IF" parent 1:3 handle 30: netem loss "${JIT}%"
    run tc filter add dev "$IF" protocol ip parent 1: prio 3 u32 match ip dst "$DEST/32" flowid 1:3
    echo "$IF: ${JIT}% de perda no trafego para $1 ($DEST)"
    exit 0
fi
if [ -n "$JIT" ]; then
    run tc qdisc add dev "$IF" parent 1:3 handle 30: netem delay "${ACAO}ms" "${JIT}ms"
else
    run tc qdisc add dev "$IF" parent 1:3 handle 30: netem delay "${ACAO}ms"
fi
run tc filter add dev "$IF" protocol ip parent 1: prio 3 u32 match ip dst "$DEST/32" flowid 1:3
echo "$IF: +${ACAO}ms${JIT:+ (jitter ${JIT}ms)} no trafego para $1 ($DEST)"
