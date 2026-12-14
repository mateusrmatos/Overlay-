// Manual de execução — TP2 ESR (overlay OTT)
#set document(title: "Manual de execução — TP2 ESR", author: ("Miguel Páscoa", "Mateus Matos", "Ricardo Eusébio"))
#set page(paper: "a4", margin: (x: 2.2cm, y: 2.3cm), numbering: "1", footer: context [
  #set text(8pt, fill: luma(110))
  ESR TP2 · PL4 · Grupo 42 · Manual de execução #h(1fr) #counter(page).display()
])
#set text(font: "Liberation Sans", size: 10pt, lang: "pt", region: "pt")
#set par(justify: true, leading: 0.62em)
#set heading(numbering: "1.1")
#show heading.where(level: 1): it => { v(0.9em); text(15pt, weight: "bold", fill: rgb("#1f3a5f"), it); v(0.3em) }
#show heading.where(level: 2): it => { v(0.5em); text(11.5pt, weight: "bold", fill: rgb("#1f3a5f"), it); v(0.15em) }
#show raw: set text(font: "DejaVu Sans Mono", size: 8.4pt)
#show raw.where(block: true): it => block(width: 100%, fill: luma(244), stroke: 0.5pt + luma(200), inset: 7pt, radius: 3pt, it)
#show raw.where(block: false): it => box(fill: luma(240), inset: (x: 2pt), outset: (y: 2pt), radius: 2pt, it)

#let nota(corpo) = block(width: 100%, fill: rgb("#e8f1fb"), stroke: (left: 2.5pt + rgb("#2f6db5")), inset: 8pt, radius: 2pt)[*Nota.* #corpo]
#let atencao(corpo) = block(width: 100%, fill: rgb("#fdeeee"), stroke: (left: 2.5pt + rgb("#c23b3b")), inset: 8pt, radius: 2pt)[*Atenção.* #corpo]
#let estrela(corpo) = block(width: 100%, fill: rgb("#fff6dc"), stroke: (left: 2.5pt + rgb("#d99a00")), inset: 8pt, radius: 2pt)[*★ Extra.* #corpo]

// ───────── Capa
#align(center)[
  #v(2.2cm)
  #text(11pt, fill: luma(90))[Universidade do Minho · Engenharia de Serviços em Rede · 2026/2027]
  #v(0.5cm)
  #text(24pt, weight: "bold", fill: rgb("#1f3a5f"))[Manual de execução]
  #v(0.2cm)
  #text(14pt)[TP2 — Serviço de entrega multimédia _overlay_ OTT]
  #v(0.7cm)
  Miguel Páscoa (nº 64007) · Mateus Matos (PG64006) · Ricardo Eusébio (nº 64022) · Grupo 42 · Turno PL4
]
#v(1.2cm)

Este manual explica, passo a passo, *como pôr tudo a funcionar* no CORE: preparar a máquina virtual, arrancar o bootstrapper, os servidores, os nós intermédios e os clientes, ver o vídeo a passar de um lado para o outro, provocar falhas, ligar e desligar os extras (em particular o `REJOIN`, que usa o bootstrapper) e juntar mais _streams_ ou mais nós. Todos os comandos aqui escritos foram confirmados contra o código entregue (`--help` de cada sub-comando e execução real dos _scripts_).

#outline(title: "Índice", depth: 2, indent: 1em)

#pagebreak()

= O que há na pasta `TP2/ott`

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [`ott.py`], [Ponto de entrada. Sub-comandos: `bootstrap`, `node`, `rotas`, `arvore`, `sim`, `importar-core`.],
  [`ottlib/`], [Código: `core.py` (lógica do protocolo, sem rede), `runtime.py` (UDP e temporizadores reais), `wire.py` (formato binário das mensagens), `sim.py` (simulador em tempo virtual), `topology.py`, `importar.py`, `estado.py`.],
  [`lancar.sh`], [Lança um nó da Figura 1 com os argumentos certos a partir do nome (`B`, `S1`, `S2`, `O2`…, `C1`…`C5`).],
  [`video.sh`], [Emite vídeo para o servidor (`emitir`) e abre o _player_ no cliente (`ver`).],
  [`netem.sh`], [Injeta latência ou perda numa ligação (para testes de falha no CORE).],
  [`cenarios/`], [Tabelas do bootstrapper (`fig1.json`, `fig1_denso.json`, `cenario1_core.json`, `cenario2_core.json`), o XML do CORE e os ficheiros de arestas do _overlay_.],
  [`mjpeg_player.py`, `media/`], [Estratégia 1 (`movie.Mjpeg` do livro): o leitor do cliente remonta as frames e mostra-as; `media/movie.Mjpeg` é o ficheiro do livro.],
  [`pcap_resumo.py`], [Lê uma captura `.pcap` e descodifica o nosso protocolo (sem Wireshark).],
  [`comparar_cenarios.py`], [Simula base / denso / denso3 e imprime, por morte, o pior buraco e os contactos ao bootstrapper (tabela da secção 7).],
  [`medir.py`, `experiencias.py`], [Medições reprodutíveis na simulação (convergência, _failover_, experiências A/B).],
  [`tests/`], [215 testes automáticos (simulação).],
  [`ROTEIRO_TESTES.md`, `RESULTADOS_CORE.md`, `RESULTADOS_AB.md`, `EXTRAS.md`], [Roteiro de testes T1–T34, resultados medidos, experiências A/B e inventário de extras.],
)

= Preparar a máquina virtual (uma vez)

Na VM do CORE, num terminal _normal_ (não de um nó), como utilizador `core`:

```bash
cd /home/core/Overlay-/TP2/ott
git fetch && git checkout miguel-extras && git pull
chmod +x lancar.sh video.sh netem.sh          # só se der "permissão negada"
python3 -m unittest discover -s tests         # deve acabar em "OK" (215 testes, ~45 s)
```

#atencao[Depois de qualquer `git pull` que mude `ottlib/` ou `ott.py`, é preciso *reiniciar todos os nós*. As correções estão do lado dos nós, não só do bootstrapper.]

== Regras do CORE que têm de se saber

- Cada terminal de nó abre como `root` numa pasta temporária (`/tmp/pycore.1/NOME.conf`). *A primeira coisa em cada terminal é* `cd /home/core/Overlay-/TP2/ott`.
- Cada terminal é independente: variáveis de ambiente (`export`) só valem nesse terminal.
- Cada nó tem o seu próprio espaço de processos: `pkill ffplay` num nó só afeta esse nó.
- Os nós não têm Internet. Tudo (Python, FFmpeg, vídeos) tem de estar já na VM.
- O _player_ tem de correr *dentro do nó cliente* (escuta em `127.0.0.1`). Para o ffplay abrir janela, no terminal normal da VM corre-se uma vez `xhost +local:` e, em cada terminal de nó que abre ffplay:

```bash
export DISPLAY=:0.0; export XDG_RUNTIME_DIR=/tmp/runtime-root; mkdir -p $XDG_RUNTIME_DIR
```

= Mapa da rede e das _streams_

O cenário base é a Figura 1 do enunciado *acrescentada de um segundo servidor* (S2), sobre o mesmo _underlay_ do CORE (`cenario3_core.xml`).

#table(columns: (auto, auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Nó*], [*Endereço*], [*Função*],
  [B], [10.0.20.21:9000], [Bootstrapper (tabela estática nome → vizinhos).],
  [S1], [10.0.20.20], [Servidor: `video1`, `video2`.],
  [S2], [10.0.16.20], [Servidor: `video3`, `video4`.],
  [O2, O3, O5, O6, O7], [10.0.24.20 · .25.20 · .21.20 · .22.20 · .23.20], [Nós intermédios (só _overlay_).],
  [C1 … C5], [10.0.18.20 · .19.20 · .16.21 · .17.20 · .17.21], [Clientes (`--no-transit`: nunca reencaminham para terceiros).],
)

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Cliente*], [*Streams pedidas*],
  [C1], [`video1`, `video3`],
  [C2], [`video1`, `video2`],
  [C3], [`video1`, `video4`],
  [C4], [`video2`, `video3`],
  [C5], [`video1`, `video2`, `video3`, `video4`],
)

Portas: _overlay_ UDP `5000`; bootstrapper `9000`; servidor de estado de cada nó `5100` (porta do _overlay_ + 100, usada pelos comandos `rotas` e `arvore`); no modo vídeo, ingestão `888N` e _player_ `999N` para a _stream_ `videoN` (ex.: `video2` → `8882` / `9992`).

= Arranque passo a passo (Figura 1 + S2)

== Ordem e comandos

Abrir um terminal por nó (duplo clique no nó no CORE). Em *cada* um, primeiro `cd /home/core/Overlay-/TP2/ott`. Ordem: *B primeiro*, depois S1, S2, os intermédios e por fim os clientes.

```bash
./lancar.sh B --trace        # bootstrapper (--trace mostra cada pedido que recebe)
./lancar.sh S1               # servidor 1 (video1, video2)
./lancar.sh S2               # servidor 2 (video3, video4)
./lancar.sh O2   # e o mesmo para O3, O5, O6, O7
./lancar.sh C1   # e o mesmo para C2, C3, C4, C5
```

O nome do nó decide o papel (`B` bootstrapper, `S*` servidor, `O*` intermédio, `C*` cliente). Nos servidores o `lancar.sh` acrescenta `--data-interval 0.1` (10 pacotes/s; `DI=1` volta a 1/s). Qualquer _flag_ extra escrita depois do nome é passada ao `ott.py node` (ex.: `./lancar.sh O5 --trace`). Para ver o comando exato sem o executar: `DRY=1 ./lancar.sh C4`.

#nota[No modo por omissão (`MODO=teste`) os servidores geram pacotes de teste e os clientes escrevem `DATA [videoN] frame #k …` no terminal. Isto serve para provar o encaminhamento sem vídeo. O vídeo real está na secção 5.]

== O que acontece ao arrancar (para explicar na defesa)

+ Cada nó envia `REGISTER` ao bootstrapper (UDP, com retransmissão) e recebe `NEIGHBOURS`: *só os vizinhos*, nunca rotas.
+ Os nós trocam `HELLO`/`ACK` (1 s) e medem o RTT; os servidores anunciam as _streams_ com `ADVERT` (de 2 s em 2 s), que acumula o custo ao longo do caminho.
+ Cada cliente escolhe a melhor rota e envia `ACTIVATE` salto a salto até ao servidor; cada nó no caminho regista quem lhe pediu (tabela de reencaminhamento). Sem clientes não há `ACTIVATE` nem `DATA`: as rotas existem mas ficam *INATIVAS*.
+ Daí em diante o bootstrapper deixa de ser usado (a menos de `REJOIN`, secção 7.2).

== Ver o estado

De qualquer terminal (usa a porta de estado dos nós, por isso os nós têm de estar a correr). *O `arvore` é só uma ferramenta de visualização externa:* corre noutro processo, pergunta a cada nó o *seu* estado local (pai, filhos, alternativas) numa porta própria (overlay + 100) e desenha a árvore. Nenhum nó a recebe, o protocolo não tem nenhuma mensagem para isso e nada no sistema a usa; `--sem-estado` desliga-a sem alterar a rede (prova: `tests/test_separacao_conhecimento.py`).

```bash
python3 ott.py arvore --topology cenarios/fig1.json               # árvore ativa de cada stream
python3 ott.py arvore --topology cenarios/fig1.json --stream video1
python3 ott.py arvore --topology cenarios/fig1.json --tabelas     # + tabela de cada nó
python3 ott.py rotas  --topology cenarios/fig1.json O6 C3         # tabela de rotas de nós concretos
```

Em cada terminal de nó também se escrevem comandos (Enter no fim):

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [`help`], [lista de comandos],
  [`status` (`s`)], [resumo do nó, vizinhos, rotas],
  [`rotas` (`r`)], [tabela de rotas detalhada],
  [`vizinhos` (`v`)], [vizinhos com `srtt`, `min_rtt`, perda e custo],
  [`watch <stream> [porta]`], [subscrever uma _stream_ (num cliente), com porta UDP local opcional],
  [`leave <stream>`], [cancelar a subscrição],
  [`switch <stream>`], [trocar de canal mantendo a porta do _player_],
  [`stats [reset]` ★], [só num *cliente*: por _stream_, pacotes recebidos, perdidos, duplicados, fora de ordem, maior intervalo e últimos buracos (usa o nº de sequência dos `DATA`). *Só visualização*: o protocolo nunca lê estes contadores; `stats reset` põe-nos a zero],
  [`abr <hd> <sd> [porta]` / `abr off` ★], [num cliente: adaptação automática entre duas qualidades (desce para a `sd` com perda ≥ 10 % numa janela de 2 s ou 2,5 s sem pacotes; volta à `hd` depois de 15 s estável, com espera crescente se falhar). Em modo teste serve qualquer par de _streams_ do mesmo servidor, p. ex. `abr video1 video2`],
  [`trace` (`t`)], [ligar/desligar o rastreio de pacotes em direto],
  [`quit` (`q`)], [saída *ordenada*: envia `BYE` aos vizinhos ★. `Ctrl+C` é um _crash_ (sem aviso).],
)

= Vídeo real pelo _overlay_

O servidor não gera vídeo: recebe-o do FFmpeg local por UDP (`--ingest videoN:888N`) e o cliente entrega-o ao _player_ local (`--player videoN:999N`). Em todos os `S*` e `C*` usa-se `MODO=video`.

```bash
# nos terminais dos servidores e dos clientes (os O* e o B não mudam)
MODO=video ./lancar.sh S1        # idem S2, C1..C5

# no servidor, numa 2.ª shell do mesmo nó:
./video.sh emitir S1             # video1 -> 8881 e video2 -> 8882   (S2: video3, video4)

# no cliente, numa 2.ª shell do mesmo nó (com o DISPLAY exportado):
./video.sh ver video1            # abre a janela da stream video1 (porta 9991)
./video.sh ver video2            # outra janela, outra stream
```

Sem ficheiros, cada _stream_ é um padrão de teste diferente (`testsrc2`, `smptebars`, `rgbtestsrc`, `testsrc`), para se ver logo qual chega a quem. O título da janela mostra o nome do nó e a _stream_.

== Vídeo a partir de um ficheiro (guião, Etapa 4)

```bash
FICHEIROS=1 ./video.sh emitir S1
```

Lê em ciclo `TP2/v1_hd.ts` (`video1`) e `TP2/v2_hd.ts` (`video2`): MPEG-TS/MPEG-2 640×360, *reenviado sem descodificar* (`-c copy`, datagramas de 1316 B). Se não houver `.ts`, usa `video1.mp4`/`video2.mp4` e converte (descodifica: pesado em VMs lentas). `video3`/`video4` não têm ficheiro e usam o padrão de teste.

#atencao[O FFmpeg emite com `-nostdin`, senão uma emissão em segundo plano fica "Stopped" à espera do teclado. Se se reiniciar a emissão, é preciso reabrir os _players_.]

#nota[Datagramas acima de 1400 B são recusados pelo servidor (`MAX_PAYLOAD`), com uma só mensagem no log. Com `pkt_size=1316` (o que o `video.sh` usa) passa.]


== Estratégia 1: `movie.Mjpeg` do livro

Alternativa ao FFmpeg: o servidor lê `media/movie.Mjpeg` (formato do livro: 5 dígitos ASCII com o tamanho + JPEG), parte cada frame em fragmentos de até 1400 B (cabeçalho de 10 B) e envia-os como `DATA`; o cliente remonta as frames e mostra-as. Em todos os `S*` e `C*` usa-se `MODO=mjpeg`.

```bash
MODO=mjpeg ./lancar.sh S1        # idem S2 e os clientes (--mjpeg videoN:media/movie.Mjpeg, 20 fps, em ciclo)

# no cliente, numa 2.ª shell do mesmo nó (antes, num terminal normal da VM: xhost +local:)
export DISPLAY=:0 XDG_RUNTIME_DIR=/tmp/runtime-root; mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
MJPEG=1 ./video.sh ver video1    # remonta as frames e abre o ffplay
python3 mjpeg_player.py 9991 --sem-janela --stats 2      # alternativa sem janela: só os contadores
```

#nota[Se o servidor reiniciar, a numeração das frames volta a 1: o leitor deteta o recuo e recomeça sozinho. Uma frame com um fragmento perdido é descartada e contada como _incompleta_.]

= Outros cenários (só muda o bootstrapper)

O _underlay_ do CORE é sempre o mesmo. Os hosts que um cenário não usa simplesmente não correm. O que muda é a tabela do bootstrapper (variável `TOPO`):

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Cenário*], [*Arranque*],
  [Base (Figura 1 + S2)], [`./lancar.sh B --trace` — usa `fig1.json`],
  [Denso (todos os nós ≥ 2 vizinhos) ★], [`TOPO=fig1_denso ./lancar.sh B --trace` e reiniciar *todos* os nós; árvore com `--topology cenarios/fig1_denso.json`],
  [Denso3 (todos os nós ≥ 3 vizinhos, N=3 do guião) ★], [`TOPO=fig1_denso3 ./lancar.sh B --trace` e reiniciar *todos* os nós; árvore com `--topology cenarios/fig1_denso3.json`],
  [Cenário 1 do guião (S1–O2–C1,C2)], [`TOPO=cenario1_core ./lancar.sh B --trace`; correm S1, O2, C1, C2; `SO_S1=1 ./lancar.sh C1` (C1 só pede `video1`); o `lancar.sh` já lança o S1 a 10 pacotes/s],
  [Cenário 2 do guião (hub O2, superior O3, inferior O7)], [`TOPO=cenario2_core ./lancar.sh B --trace`; correm S1, O2, O3, O7, C1, C2; `SO_S1=1 ./lancar.sh C1`],
)

= Que cenário apresentar ao professor

*O que muda de um cenário para o outro.* Muda *só o _overlay_*, isto é, a lista de vizinhos de cada nó que está no ficheiro do bootstrapper (`cenarios/*.json`, escolhido com `TOPO`). O _underlay_ do CORE (`cenario3_core.xml`, o desenho com n1–n15) é o mesmo, o código dos nós é o mesmo, os comandos são os mesmos. Cada nó continua a receber do bootstrapper apenas os seus vizinhos diretos (nunca a árvore). Trocar de cenário é, por isso, trocar um ficheiro de configuração: não se altera uma linha de código nem se mexe no CORE.

#table(columns: (auto, auto, auto, auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Cenário*], [*Ligações*], [*Vizinhos (mín.)*], [*HELLO/s*], [*Para que serve*],
  [Base (Figura 1 + S2)], [14], [1], [6,4], [O que o guião pede, tal e qual. Demonstra o protocolo, a árvore partilhada e o _failover_. Tem pontos únicos de falha (o S1 só liga ao O2; os clientes têm 1 vizinho).],
  [Denso ★ (≥ 2 vizinhos)], [20], [2], [14,8], [Passo intermédio: cada cliente e o S1 passam a ter 2 caminhos.],
  [Denso3 ★ (≥ 3 vizinhos)], [27], [3], [30,6], [O mais robusto (N=3 sugerido no guião): mortes simples recuperam em 0,1 a 2,3 s sem falar com o bootstrapper.],
)

*Pior buraco de vídeo em qualquer cliente (s) e contactos ao bootstrapper depois do arranque.* Valores da simulação (`python3 comparar_cenarios.py`, 10 DATA/s, morte aos 60 s, fim aos 90 s). Os valores marcados com "CORE" foram também medidos no CORE.

#table(columns: (auto, auto, auto, auto), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Morte*], [*Base*], [*Denso*], [*Denso3*],
  [nenhuma], [0,10 · 0 contactos], [0,10 · 0], [0,10 · 0],
  [O2], [30,1 (sem fim) · 0], [2,41 · 0], [1,10 · 0],
  [O3], [10,2 · 1], [1,01 · 0], [0,10 · 0],
  [O5], [10,3 · 2], [4,41 · 0], [2,31 · 0 (CORE: 2,33)],
  [O6], [10,2 · 1], [1,00 · 0], [0,90 · 0],
  [O7], [10,3 · 1], [4,41 · 0], [1,00 · 0 (CORE: 0,91)],
  [O2 e, 2 s depois, O7], [30,1 (sem fim) · 1], [4,61 · 0], [1,10 · 0],
)

*Como ler a tabela (para dizer na defesa).*
- No *base*, quando morre um intermédio há um cliente que fica com um só vizinho morto. Fica isolado, espera 10 s de silêncio total e só então faz REJOIN ao bootstrapper (por isso ~10 s). Quando morre o O2, o S1 fica sem nenhuma ligação (o único vizinho do S1 é o O2): isso é uma partição real da topologia, sem solução possível. As _streams_ do S2 continuam a chegar.
- No *denso* e no *denso3* há alternativas já conhecidas pelos nós (`alternativas`): a recuperação é local, sem bootstrapper, e o buraco é só o tempo de detetar o silêncio e esperar pelo ADVERT.
- O *custo* do denso3 é controlo: cerca do dobro de HELLO por segundo (30,6 contra 14,8).
- *Limite assumido:* três mortes seguidas (por exemplo O2+O5+O7) partem mesmo a rede, em qualquer cenário.
- Com 1 DATA/s os buracos são maiores (cerca de 4 s numa morte), porque a suspeita de silêncio é proporcional ao intervalo entre pacotes. Por isso o `lancar.sh` lança o S1 e o S2 com `--data-interval 0.1` (10/s, mais próximo de vídeo real e igual à simulação); `DI=1 ./lancar.sh S1` volta a 1/s (terminais menos cheios). Quem arranca o `ott.py node` à mão fica com 1/s por omissão.

*Que cenário mostrar e o que dizer.* Mostram-se os dois, pela ordem:
1. *Base primeiro*, porque é o que o guião pede (Figura 1 + S2). Prova que a solução cumpre os requisitos e mostra o limite: pontos únicos de falha e REJOIN (10 s).
2. *Denso3 depois*, como extra ★: "o código é exatamente o mesmo; só trocámos a lista de vizinhos do bootstrapper. Com 3 vizinhos por nó, uma morte recupera em cerca de 1 s e sem bootstrapper". O professor pode escolher qual quer ver primeiro: qualquer um arranca com um comando.

#atencao[Trocar de cenário = parar todos os nós, arrancar o B com o `TOPO` novo e arrancar de novo *todos* os nós (um minuto). Convém ter os terminais preparados e fazer a troca com calma.]

== Roteiro da demonstração (cerca de 10 minutos)

1. *Base.* `./lancar.sh B --trace`, os outros nós (o S1 e o S2 já saem a 10 pacotes/s). Mostrar `vizinhos` num nó (só vizinhos diretos) e `arvore` (observador externo, nunca usado pelo sistema).
2. *Fluxo.* Os clientes escrevem `DATA`; o C3 pede video1 e video4 (dois servidores). Num cliente, `stats reset`.
3. *Morte do O7 (Ctrl+C).* Explicar a escada: métrica, suspeita, CAIU, expiração, REJOIN. No C3 `stats`: o `maior intervalo` é o buraco medido. `arvore` outra vez: continua a ser árvore.
4. *Isolamento* (opcional, base): matar o vizinho único de um cliente → ao fim de ~10 s aparece o REJOIN no B e o cliente volta. Mostra a morte catastrófica.
5. *Denso3.* Parar tudo, `TOPO=fig1_denso3 ./lancar.sh B --trace`, relançar todos os nós. Matar o O7 (≈1 s) e o O5 (≈2,3 s); B sem REJOIN. Opcional: O2 e 2 s depois O7.
6. *Fecho.* Mostrar `comparar_cenarios.py` (a tabela acima), `python3 -m unittest discover -s tests` (215 testes OK) e a secção "Regra de conhecimento" do `EXTRAS.md`.

= Falhas e extras: como ligar, desligar e provocar

== Provocar falhas

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Quero*], [*Faço*],
  [_Crash_ de um nó], [`Ctrl+C` no terminal dele (ou fechá-lo). Os vizinhos detetam em ~1 s (suspeita) e ~3 s (CAIU).],
  [Saída ordenada ★], [escrever `quit` no terminal do nó. Os vizinhos reencaminham em milissegundos (BYE).],
  [Voltar], [`./lancar.sh O7` outra vez no terminal.],
  [Latência numa ligação], [`./netem.sh O7 500` (ou `1000`); com jitter: `./netem.sh O7 500 50`; limpar: `./netem.sh O7 limpar`],
  [Perda numa ligação], [`./netem.sh O7 perda 20`; buraco negro: `./netem.sh O7 perda 100`; limpar: `./netem.sh O7 limpar`],
  [Ver regras ativas], [`./netem.sh ver`  (`DRY=1 ./netem.sh O7 500` mostra os comandos sem os executar)],
)

O `netem.sh` atua só no tráfego *que sai deste nó para o vizinho indicado*. Para uma ligação nos dois sentidos corre-se também no outro nó.

== O `REJOIN` e o bootstrapper ★

O bootstrapper só devia servir no arranque. O nosso extra de "morte catastrófica" faz uma única exceção: se um nó fica *10 s seguidos sem nenhum vizinho vivo*, pede vizinhos novos ao bootstrapper (`REJOIN`). A espera de 10 s evita falsos alarmes (um salto de latência não o dispara). Numa saída ordenada (`quit`) a espera não existe.

*Variante A — com `REJOIN` (omissão):* não é preciso fazer nada.

*Variante B — sem `REJOIN`* (o bootstrapper só serve no arranque): acrescenta-se `--sem-rejoin` *em cada nó*, não no bootstrapper:

```bash
./lancar.sh O5 --sem-rejoin
./lancar.sh C4 --sem-rejoin           # o mesmo para todos os nós
```

#table(columns: (auto, 1fr, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [], [*Com `REJOIN`*], [*`--sem-rejoin`*],
  [Nó que perde o único vizinho], [volta a ligar-se ~10 s depois (BYE: de imediato)], [fica sem _stream_ até o vizinho voltar],
  [Bootstrapper depois do arranque], [1–2 contactos só em morte catastrófica], [0 contactos (sempre)],
  [Cenário denso], [0 `REJOIN` em mortes simples e duplas], [igual (nunca é preciso)],
)

#estrela[Se o bootstrapper *morrer* depois do arranque, a rede continua a funcionar. O que deixa de ser possível é entrar de novo na rede (e o `REJOIN`).]

== Outras _flags_ de `ott.py node`

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [`--serve STREAM`], [servidor: anuncia a _stream_ (modo teste; repetível)],
  [`--watch STREAM`], [cliente: pede a _stream_ (repetível)],
  [`--ingest STREAM:PORTA`], [servidor em modo vídeo: ingestão FFmpeg local (repetível)],
  [`--player STREAM:PORTA`], [cliente em modo vídeo: entrega ao _player_ local (repetível)],
  [`--abr HD:SD:PORTA` ★], [cliente: ABR automático entre duas _streams_ (a de alta e a de baixa qualidade) com um só _player_ na porta indicada],
  [`--keepalive` ★], [os dados fazem de _keepalive_ nas arestas ativas (menos `HELLO`, deteção mais rápida). O `lancar.sh` liga-o sempre],
  [`--no-transit`], [modo folha: não reencaminha `ADVERT` nem tráfego para terceiros (os clientes). Um servidor que o use continua a anunciar as suas _streams_ locais. O bootstrapper sabe, pela configuração (nós `Cn`), que os clientes não são de trânsito e não os sugere num `REJOIN`],
  [`--sem-rejoin` ★], [desliga o `REJOIN` (ver acima)],
  [`--mjpeg STREAM:FICHEIRO[:FPS]` ★], [servidor em modo Mjpeg: lê o `.Mjpeg` do livro (20 fps por omissão, em ciclo) e envia-o fragmentado (Estratégia 1)],
  [`--sem-custo-infinito` ★], [desliga o `ADVERT` com custo infinito e o veneno inverso (os nós esperam pelos temporizadores)],
  [`--hist-abs-ms MS` ★], [margem absoluta da histerese na troca de pai (omissão 1 ms; 0 = só os 15 %)],
  [`--sem-rejoin-alargado` ★], [o `REJOIN` só atua no isolamento total (sem a extensão «vizinhos vivos mas sem caminho há 10 s»)],
  [`--sem-perda` ★], [experiência A/B: a métrica ignora a perda e usa só o atraso medido],
  [`--sem-estado`], [não abre a porta de estado (`rotas`/`arvore` deixam de funcionar para este nó)],
  [`--trace`], [mostra os pacotes em direto],
  [`--data-interval S`], [servidor em modo teste: intervalo entre `DATA` (s); omissão do `ott.py` 1 s. O `lancar.sh` usa 0,1 s (variável `DI`)],
  [`--port`, `--bind`], [porta do _overlay_ (5000) e endereço de escuta (só para testes locais)],
)

Para correr *sem* `--keepalive` (ex.: comparar o _baseline_), lança-se o comando diretamente: `python3 ott.py node --name O5 --boot 10.0.20.21:9000`.

= Mais _streams_, mais servidores, mais nós

== Mais _streams_ (sem tocar no código)

Os nomes de _stream_ são livres. Um servidor pode anunciar várias; um cliente pode pedir várias. Exemplo: acrescentar `video5` ao S1 e fazer o C3 pedi-la, em modo teste:

```bash
python3 ott.py node --name S1 --boot 10.0.20.21:9000 --keepalive \
        --serve video1 --serve video2 --serve video5
python3 ott.py node --name C3 --boot 10.0.20.21:9000 --keepalive --no-transit \
        --watch video1 --watch video4 --watch video5
```

Em modo vídeo, cada _stream_ precisa de uma porta de ingestão (servidor) e de uma de _player_ (cliente):

```bash
python3 ott.py node --name S1 --boot 10.0.20.21:9000 --keepalive \
        --ingest video1:8881 --ingest video2:8882 --ingest video5:8885
python3 ott.py node --name C3 --boot 10.0.20.21:9000 --keepalive --no-transit \
        --player video1:9991 --player video5:9995
```

E o FFmpeg do servidor passa a emitir para a nova porta, por exemplo:

```bash
ffmpeg -nostdin -re -f lavfi -i testsrc=size=640x360:rate=25 -c:v mpeg2video -b:v 800k \
       -f mpegts "udp://127.0.0.1:8885?pkt_size=1316"
ffplay -fflags nobuffer -flags low_delay -i udp://127.0.0.1:9995      # no cliente
```

Um cliente também pode mudar durante a execução: `watch video5`, `leave video5` ou `switch video5` no terminal do nó.

== Tornar permanente no `lancar.sh`

As _streams_ de cada nó estão nas linhas do `case` no fim do `lancar.sh` (por exemplo `S1) … $(serve_args video1 video2)` e `C3) … $(watch_args video1 video4)`). Basta acrescentar `video5` à lista. Para o modo vídeo, a porta sai do número (`video5` → `8885`/`9995`); o `video.sh` só conhece `video1`–`video4`, por isso para novas _streams_ acrescenta-se a fonte de teste (função `fonte`) ou emite-se à mão como acima.

== Mais nós ou outra topologia

O bootstrapper lê uma tabela estática (JSON) com os nós, os seus endereços e as ligações. Um nó que não conste da tabela recebe uma lista de vizinhos vazia (o bootstrapper escreve "REGISTER de nó desconhecido … lista vazia"). Duas formas de a obter:

1. *A partir do CORE* (recomendado): desenhar a topologia no CORE, exportar o XML para `cenarios/` e escrever um ficheiro de arestas do _overlay_ (uma por linha, `A-B`; `#` para comentários). Depois:

```bash
python3 ott.py importar-core --xml cenarios/cenario3_core.xml \
        --overlay cenarios/fig1_denso_overlay.txt --out cenarios/minha_topo.json
TOPO=minha_topo ./lancar.sh B --trace       # no terminal do bootstrapper
```

  Para cenários que usam só parte dos hosts do XML, juntar `--so-usados`. O atraso assumido por ligação do _underlay_ sem `netem` é `--base-ms` (omissão: 1 ms).
2. *À mão*: copiar `cenarios/fig1.json` e editar `nodes` (nome → endereço de gestão) e `links` (`a`, `b`, endereços e `delay_ms`).

Como os nomes dos nós decidem o papel no `lancar.sh` (`B`, `S*`, `O*`, `C*`), um novo `O8` ou `C6` já é reconhecido como intermédio/cliente; o `C6` precisa de uma linha própria no `case` com as _streams_ que quer.

= Medir e provar

== Captura no CORE e leitura com `pcap_resumo.py`

```bash
# numa 2.ª shell do nó (ex.: C3, que só tem um vizinho):
tcpdump -i any -n -w /home/core/captura_C3.pcap udp port 5000
# depois, parar (Ctrl+C) e:
python3 pcap_resumo.py /home/core/captura_C3.pcap --topology cenarios/fig1.json
python3 pcap_resumo.py /home/core/captura_C3.pcap --topology cenarios/fig1.json --buracos 1.5
```

Mostra, por tipo (HELLO, ACK, ADVERT, ACTIVATE, BYE, DATA…), quem fala com quem, o `msg_id`, os campos, e o *maior buraco de `DATA` por (destino, _stream_)*: é a medida do _failover_ que usamos no relatório. `--tudo` lista todos os pacotes de controlo; `--max N` limita; `--buracos S` lista todos os intervalos de `DATA` acima de `S` segundos.

== Na simulação (tempo virtual, sem CORE)

```bash
# um nó morre aos 20 s; vemos o C3 recuperar
python3 ott.py sim --topology cenarios/fig1.json --serve S1:video1 --watch C3:video1 \
        --kill O7 --kill-at 20 --ate 40 --sem-trace

# convergência, regime, failover e contactos ao bootstrapper
python3 medir.py --topology cenarios/fig1.json --serve S1:video1 --watch C3:video1 --kill O7 --kill-at 40

# experiências A/B reprodutíveis (RESULTADOS_AB.md)
python3 experiencias.py
```

Outras _flags_ de `ott.py sim` e dos observadores (só visualização/simulação):

#table(columns: (auto, 1fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [`--spread S`], [intervalo entre os arranques dos nós na simulação (omissão 0,5 s)],
  [`--loss-gestao P`], [perda (0 a 1) nas mensagens com o bootstrapper, para testar a retransmissão do registo],
  [`--seed N`], [semente do gerador aleatório (resultados reprodutíveis; omissão 1)],
  [`--restart-at T`], [instante em que o nó morto ressuscita (com `--kill` e `--kill-at`)],
  [`--timeout S` (`rotas`, `arvore`)], [tempo a esperar pela resposta de cada nó ao pedido de estado (omissão 0,8 s)],
  [`--ingest-port P`, `--player-port P`], [compatibilidade com a versão anterior: equivalem a `--ingest STREAM:PORTA` (primeira _stream_ de `--serve`) e à porta por omissão do _player_],
)

Exemplo da saída de `medir.py` (valores reais, Figura 1): 71,1 pacotes/s no total (67,1 de controlo), *0 pacotes ao bootstrapper depois do arranque*, primeiro dado do C3 em 1,23 s e 1,0 s sem dados após a morte do O7.

== Testes automáticos

```bash
python3 -m unittest discover -s tests          # 215 testes, ~ 45 s
python3 -m unittest tests.test_bye -v          # só os do BYE
```

= Problemas frequentes

#table(columns: (1fr, 1.2fr), stroke: 0.4pt + luma(190), inset: 5pt,
  [*Sintoma*], [*Causa e solução*],
  [`No such file` ao correr `./lancar.sh`], [terminal de nó abre em `/tmp/pycore…`: fazer primeiro `cd /home/core/Overlay-/TP2/ott`.],
  [`arvore`/`rotas` não ligam], [nós ainda não arrancados, ou arrancados com `--sem-estado`; ou `--topology` de outro cenário.],
  [Um nó fica sem vizinhos logo ao arrancar], [o B está parado, ou a tabela (`TOPO`) não tem esse nome (o B escreve "REGISTER de nó desconhecido … lista vazia" e lista os nomes que conhece). Reiniciar o B com o cenário certo e *depois* os outros nós.],
  [Comportamento antigo depois de um `git pull`], [há nós ainda a correr a versão velha. Reiniciar *todos*.],
  [ffplay: "No available video device"], [faltou `xhost +local:` na VM ou os `export DISPLAY…` do nó (secção 2.1).],
  [Duas janelas "video1"], [são de nós diferentes (o título mostra o nome do nó); `pkill ffplay` só afeta o nó onde se corre.],
  [Vídeo parado e ffmpeg a 90 % de CPU], [um `.mp4` H.264 grande a ser descodificado numa VM ARM lenta. Usar os `.ts` (`FICHEIROS=1`, sem descodificar).],
  [Emissão FFmpeg "Stopped"], [faltou `-nostdin` (o `video.sh` já o usa).],
  [Cliente sem _stream_ depois de morrer o único vizinho], [esperado com `--sem-rejoin`; com `REJOIN` recupera ~10 s depois.],
  [Janelas paradas depois de reiniciar a emissão], [reabrir os _players_ (`./video.sh ver videoN`).],
)

= Receita rápida (para a defesa)

```bash
# 0. (uma vez) git pull, testes, xhost +local:
# 1. B, S1, S2, O2 O3 O5 O6 O7, C1..C5            -> ./lancar.sh <NOME>   (cd antes!)
python3 ott.py arvore --topology cenarios/fig1.json            # mostrar a árvore
# 2. vídeo:  MODO=video ./lancar.sh S1/S2/C1..C5 ; ./video.sh emitir S1 ; ./video.sh ver video1
# 3. falha:  Ctrl+C no O7  (crash)   vs   quit no O7  (BYE)     -> comparar o buraco
# 4. rede ruim: ./netem.sh O7 500   |   ./netem.sh O7 perda 20  |  ./netem.sh O7 limpar
# 5. sem REJOIN: relançar os nós com --sem-rejoin
# 6. denso: TOPO=fig1_denso ./lancar.sh B --trace  (reiniciar todos os nós)
# 7. prova: tcpdump + pcap_resumo.py --buracos 1.5
```
