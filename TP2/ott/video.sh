#!/bin/bash
# Video real pelo overlay (modo MODO=video do lancar.sh).
#   video.sh emitir S1        -> no S1: emite video1 (-> 127.0.0.1:8881) e video2 (-> 8882)
#   video.sh emitir S2        -> no S2: emite video3 (8883) e video4 (8884)
#   video.sh ver video2       -> num cliente: abre o player da stream video2 (porta 9992)
#   FICHEIROS=1 video.sh emitir S1   -> em vez de padroes de teste, le TP2/video1.mp4 e TP2/video2.mp4 (ficheiros de video, em ciclo)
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
ficheiro_de() {  # FICHEIROS=1: le o video de um ficheiro (video1.mp4, video2.mp4 em TP2/); sem ficheiro, usa o padrao de teste
  local f="${VIDEOS:-$(dirname "$0")/..}/video$1.mp4"
  [ "${FICHEIROS:-0}" = 1 ] && [ -f "$f" ] && echo "$f"
}
emite() {  # $1 = numero da stream
  local f; f=$(ficheiro_de $1)
  if [ -n "$f" ]; then   # servidor que le o video de um ficheiro (em ciclo) e o envia em pacotes numerados pelo overlay
    ffmpeg -loglevel error -re -stream_loop -1 -i "$f" -an -vf "scale=640:360" \
           -c:v mpeg2video -b:v 800k -g 12 -f mpegts "udp://127.0.0.1:888$1?pkt_size=1316"
    return
  fi
  ffmpeg -loglevel error -re -f lavfi -i "$(fonte $1)=size=640x360:rate=25" -vf "$(filtro $1)" \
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
    exec ffplay -fflags nobuffer -flags low_delay -window_title "$2" -i "udp://127.0.0.1:999$n" ;;
  *) echo "uso: video.sh emitir S1|S2 | ver videoN"; exit 1 ;;
esac
