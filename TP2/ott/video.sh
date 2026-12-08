#!/bin/bash
# Video real pelo overlay.   uso:  video.sh emitir   (no S1)      video.sh ver   (num cliente)
case "$1" in
  emitir) exec ffmpeg -re -f lavfi -i testsrc2=size=640x360:rate=25 -c:v mpeg2video -b:v 800k -f mpegts "udp://127.0.0.1:8888?pkt_size=1316" ;;
  ver)    exec ffplay -fflags nobuffer -flags low_delay -i udp://127.0.0.1:9999 ;;
  *)      echo "uso: video.sh emitir | ver"; exit 1 ;;
esac
