#!/bin/bash
# Video real pelo overlay (modo MODO=video do lancar.sh).
#   video.sh emitir S1        -> no S1: emite video1 (-> 127.0.0.1:8881) e video2 (-> 8882)
#   video.sh emitir S2        -> no S2: emite video3 (8883) e video4 (8884)
#   video.sh ver video2       -> num cliente: abre o player da stream video2 (porta 9992)
#   MJPEG=1 video.sh ver video2       -> igual, para o MODO=mjpeg do lancar.sh (Estrategia 1: frames JPEG do movie.Mjpeg do livro; sem emitir: o proprio S1 le o ficheiro)
#   FICHEIROS=1 video.sh emitir S1   -> em vez de padroes de teste, le ficheiros de video em ciclo: TP2/v1_hd.ts e v2_hd.ts (MPEG-2, so reenvia),
#                                       ou TP2/videoN.mp4 se nao houver .ts (converte; pesado em VMs lentas). video3/4 nao tem ficheiro: padrao de teste
# Cada stream tem um padrao de teste diferente, para se ver logo qual chega a cada cliente.
fonte() {  # $1 = numero da stream
  case "$1" in
    1) echo testsrc2 ;; 2) echo smptebars ;; 3) echo rgbtestsrc ;; 4) echo testsrc ;;
  esac
}
filtro() {  # padroes estaticos (barras, gradientes) rodam de cor, para se ver que o video esta vivo
  case "$1" in
    2|3) echo "hue=H=2*PI*t/8" ;;
    *)   echo "null" ;;
  esac
}
ficheiro_de() {  # FICHEIROS=1: le o video de um ficheiro em TP2/ (preferencia: vN_hd.ts, ja em MPEG-2 640x360; senao videoN.mp4)
  [ "${FICHEIROS:-0}" = 1 ] || return
  local d="${VIDEOS:-$(dirname "$0")/..}"
  if [ -f "$d/v$1_hd.ts" ]; then echo "$d/v$1_hd.ts"; elif [ -f "$d/video$1.mp4" ]; then echo "$d/video$1.mp4"; fi
}
emite() {  # $1 = numero da stream
  local f; f=$(ficheiro_de $1)
  case "$f" in
    *.ts)   # ja esta em MPEG-TS/MPEG-2: so reenvia (sem descodificar: quase nao gasta CPU), em ciclo, em pacotes de 1316 B
      ffmpeg -nostdin -loglevel error -re -stream_loop -1 -i "$f" -an -c copy -f mpegts "udp://127.0.0.1:888$1?pkt_size=1316"
      return ;;
    *.mp4)  # formato qualquer: converte para MPEG-2 640x360 (descodifica: pesado em VMs lentas)
      ffmpeg -nostdin -loglevel error -re -stream_loop -1 -i "$f" -an -vf "scale=640:360" \
             -c:v mpeg2video -b:v 800k -g 12 -f mpegts "udp://127.0.0.1:888$1?pkt_size=1316"
      return ;;
  esac
  ffmpeg -nostdin -loglevel error -re -f lavfi -i "$(fonte $1)=size=640x360:rate=25" -vf "$(filtro $1)" \
         -c:v mpeg2video -b:v 800k -g 12 -f mpegts "udp://127.0.0.1:888$1?pkt_size=1316"
}
case "$1" in
  emitir)
    case "$2" in
      S1) emite 1 & emite 2 & wait ;;
      S2) emite 3 & emite 4 & wait ;;
      *)  echo "uso: video.sh emitir S1|S2"; exit 1 ;;
    esac ;;
  ver)
    n=${2#video}
    [ -n "$n" ] || { echo "uso: video.sh ver video1..video4"; exit 1; }
    # MJPEG=1 (MODO=mjpeg): remonta as frames JPEG fragmentadas (Estrategia 1) e mostra-as com o ffplay
    [ "${MJPEG:-0}" = 1 ] && exec python3 "$(dirname "$0")/mjpeg_player.py" "999$n" ${MJPEG_ARGS}
    exec ffplay -fflags nobuffer -flags low_delay -window_title "$(hostname) $2" -i "udp://127.0.0.1:999$n" ;;
  *) echo "uso: video.sh emitir S1|S2 | ver videoN (MJPEG=1 para o modo mjpeg)"; exit 1 ;;
esac
