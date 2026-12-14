"""Estrategia 1 do guiao (ficheiro .Mjpeg do livro) sobre o overlay.

Modulo PURO (so `struct` e `io`): nao importa `core` nem `wire`, e o `core` nao o
importa. O overlay continua a transportar bytes opacos (DATA); a fragmentacao e a
remontagem vivem so nas pontas (servidor que le o ficheiro; leitor do cliente).

Formato do ficheiro (VideoStream.py do livro): cada frame = 5 digitos ASCII com o
tamanho em bytes + os bytes do JPEG.

Formato do fragmento (cabecalho de 10 B):  !2sIHH
    magic b"MJ" | n.o da frame (4 B) | indice do fragmento (2 B) | total de fragmentos (2 B)
Uma frame de ~8,5 KB passa a ~7 fragmentos de <=1400 B (MAX_PAYLOAD do overlay), para
nao haver fragmentacao IP. Um corpo MPEG-TS comeca por 0x47, logo e distinguivel.
"""
import struct

MAGIC = b"MJ"
CAB = struct.Struct("!2sIHH")
MAX_PAYLOAD = 1400            # igual a core.MAX_PAYLOAD (verificado em tests)


def le_frames(caminho):
    """Gera os JPEG do ficheiro .Mjpeg (formato do livro)."""
    with open(caminho, "rb") as f:
        while True:
            t = f.read(5)
            if len(t) < 5:
                return
            try:
                n = int(t)
            except ValueError:
                return
            jpg = f.read(n)
            if len(jpg) < n:
                return
            yield jpg


def fragmenta(n_frame, jpeg, max_payload=MAX_PAYLOAD):
    """Parte um JPEG em fragmentos prontos a enviar como payload de DATA."""
    corpo = max_payload - CAB.size
    if corpo <= 0:
        raise ValueError("max_payload demasiado pequeno")
    total = max(1, -(-len(jpeg) // corpo))
    if total > 0xFFFF:
        raise ValueError("frame demasiado grande")
    n_frame &= 0xFFFFFFFF
    return [
        CAB.pack(MAGIC, n_frame, i, total) + jpeg[i * corpo:(i + 1) * corpo]
        for i in range(total)
    ]


def parse_fragmento(dados):
    """(n_frame, indice, total, corpo) ou None se nao for um fragmento valido."""
    if len(dados) < CAB.size:
        return None
    magic, n, i, total = CAB.unpack_from(dados)
    if magic != MAGIC or total == 0 or i >= total:
        return None
    return n, i, total, dados[CAB.size:]


class Remontador:
    """Remonta frames a partir de fragmentos (possivelmente perdidos/desordenados/duplicados).

    - Uma frame so e entregue quando tem todos os fragmentos.
    - Frames mais antigas do que a ultima entregue sao ignoradas (nao se volta atras).
    - Quando chega um fragmento de uma frame mais nova, as frames pendentes mais antigas
      sao dadas como incompletas (contador `incompletas`).
    - Se a numeracao recua muito (servidor reiniciado), recomeca (`reinicios`).
    - `saltadas`: frames cujo numero nunca chegou sequer a abrir (perda total) — conta
      os buracos na numeracao entre frames entregues/abertas.
    """

    MAX_PENDENTES = 4
    # Se a numeracao recua mais do que isto (frames), o servidor reiniciou (voltou ao n.o 1) ou a stream passou a vir
    # de outro servidor: recomeca-se. Sem isto o leitor ignorava tudo como "antigo" ate a numeracao nova ultrapassar
    # a antiga. 50 frames = 2,5 s a 20 fps, muito mais do que qualquer desordem normal.
    RECUO_REINICIO = 50

    def __init__(self):
        self.pendentes = {}       # n_frame -> {"total": int, "partes": {i: bytes}}
        self.ultima = -1          # ultima frame entregue
        self.maior_vista = -1
        self.completas = 0
        self.incompletas = 0
        self.saltadas = 0
        self.duplicados = 0
        self.invalidos = 0
        self.reinicios = 0

    def adiciona(self, dados):
        """Devolve o JPEG completo (bytes) quando uma frame fica completa, senao None."""
        p = parse_fragmento(dados)
        if p is None:
            self.invalidos += 1
            return None
        n, i, total, corpo = p
        if self.ultima - n > self.RECUO_REINICIO:
            self.pendentes.clear()
            self.ultima = self.maior_vista = -1
            self.reinicios += 1
        if n <= self.ultima:
            self.duplicados += 1
            return None
        if n > self.maior_vista:
            if self.maior_vista >= 0 and n > self.maior_vista + 1:
                self.saltadas += n - self.maior_vista - 1
            self.maior_vista = n
        ent = self.pendentes.get(n)
        if ent is None:
            ent = {"total": total, "partes": {}}
            self.pendentes[n] = ent
        elif ent["total"] != total:
            self.invalidos += 1
            return None
        if i in ent["partes"]:
            self.duplicados += 1
            return None
        ent["partes"][i] = corpo
        out = None
        if len(ent["partes"]) == total:
            out = b"".join(ent["partes"][k] for k in range(total))
            del self.pendentes[n]
            self.ultima = n
            self.completas += 1
            # tudo o que ficou para tras sem completar e incompleto
            for m in [m for m in self.pendentes if m < n]:
                del self.pendentes[m]
                self.incompletas += 1
        # limita a memoria: descarta as pendentes mais antigas
        while len(self.pendentes) > self.MAX_PENDENTES:
            m = min(self.pendentes)
            del self.pendentes[m]
            self.incompletas += 1
        return out

    def resumo(self):
        return (f"frames completas={self.completas} incompletas={self.incompletas} "
                f"saltadas={self.saltadas} duplicados={self.duplicados} invalidos={self.invalidos} "
                f"reinicios={self.reinicios}")
