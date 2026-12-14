# Roteiro de testes no CORE (Figura 1 + S2, multi-stream)

Cenarios do guiao -> ficheiros:  Cenario 1 = cenario1_core.json | Cenario 2 = cenario2_core.json | Cenario 3 (Figura 1 + S2) = fig1.json (e fig1_denso.json).
Todos sobre o MESMO underlay do CORE (cenario3_core.xml): os hosts que um cenario nao usa simplesmente nao correm.

Dois cenarios, o mesmo underlay do CORE (so muda a tabela do bootstrapper):
- BASE  = Figura 1 do guiao + S2 (cenarios/fig1.json)            -> ./lancar.sh B
- DENSO = BASE + 6 ligacoes redundantes (fig1_denso.json)         -> TOPO=fig1_denso ./lancar.sh B
  (C1-O2, C2-O6, C3-O7, C4-O3, C5-O7, S1-O3: todos os nos ficam com >= 2 vizinhos; os nos NAO mudam, so o B)

Streams: S1 -> video1, video2 | S2 -> video3, video4.
Clientes: C1 {1,3} · C2 {1,2} · C3 {1,4} · C4 {2,3} · C5 {1,2,3,4}.
Pontos unicos de falha no BASE (um so vizinho): C2-O7, C4/C5-O5, C3-O6, C1-O3, S1-O2. No DENSO nao ha nenhum.

## 0. Preparar (uma vez)
Na VM do CORE:  cd /home/core/Overlay-/TP2/ott && git fetch && git checkout miguel-extras && git pull
(ou copiar a pasta TP2/ott do Mac). Correr os testes da simulacao:  python3 -m unittest discover -s tests  (215 OK, ~45 s; correr sozinho).
IMPORTANTE: depois de um git pull, reiniciar TODOS os nos (as correcoes sao do lado dos nos, nao so do B).

## 1. Arrancar (um terminal por no; o CORE abre-os com duplo clique)
B primeiro, depois S1, S2, O2 O3 O5 O6 O7, depois C1..C5:      ./lancar.sh B --trace     ./lancar.sh S1     ./lancar.sh O5 ...
Qualquer no aceita comandos escritos no terminal (help, rotas, vizinhos, watch, leave, switch, trace, quit).

## 2. Testes (marca OK/falhou e guarda o output para o relatorio)
T1  Arvore:            python3 ott.py arvore --topology cenarios/fig1.json   (num TERMINAL DE UM NO do CORE, nao na consola interativa nem no terminal da VM; mostra a arvore ativa de cada stream; e so visualizacao)
T2  Rotas de um no:    python3 ott.py rotas --topology cenarios/fig1.json O6 C3
T3  Todos recebem:     clientes mostram "DATA [videoN]" das suas streams (T1 tem de mostrar cada cliente na arvore)
NOTA: o lancar.sh lanca S1 e S2 a 10 DATA/s (--data-interval 0.1; DI=1 volta a 1/s). Com 1/s uma morte de no deixa ~4 s sem video (a suspeita de silencio e proporcional ao intervalo entre pacotes); com 10/s ~1 s, como na simulacao.
T4  Morte de no:       kill do O7 (fechar o terminal / Ctrl+C) -> C3/C1 mudam de pai em ~1 s; C2 fica sem stream (ponto unico)
T5  Regresso:          voltar a lancar O7 -> volta a ser anunciado, rotas melhores regressam sem oscilar (ver T1)
T6  Latencia:          ./netem.sh O7 500   (e 1000)   -> NINGUEM pode ser dado como CAIU; stream continua; ./netem.sh limpar
                       (se o tc falhar, DRY=1 ./netem.sh O7 500 mostra os comandos)
T7  Sem oscilacao:     com 500 ms em O7, as rotas nao mudam em loop (contar linhas "failover" nos terminais)
T8  Video real:        MODO=video ./lancar.sh S1 (e S2, O*, C*) ; ./video.sh emitir S1 ; ./video.sh ver video2
                       (MODO=video tem de ser usado em TODOS os S* e C*; os C* abrem um player por stream)
T10 Perda (netem):     no O7: ./netem.sh O6 perda 20  -> O6 muda video1 de O7 para O5 uma so vez (custo O7 sobe, sem CAIU); ./netem.sh O6 limpar -> volta ao O7 (~20 s depois, uma so vez)
T11 Buraco negro:      no O7: ./netem.sh O6 perda 100 -> suspeita 0.9 s, failover ~1.2 s (ADVERT novo do O5), CAIU 3.2 s; video congela ~1 s; limpar -> O7 volta a vizinho e a origem
T12 Falhas multiplas:  matar O7 e 2 s depois O5 -> C2 (REJOIN->O2), C4/C5 (REJOIN->O3 e O6) recuperam ~10 s depois (confirmacao de 10 s antes do REJOIN); C1 perde video3 e C3 perde video1 (particao real: clientes --no-transit nunca fazem de rele); relancar O7/O5 -> tudo volta, sem vaivem
T13 Dois servidores:   matar S1 e S2 -> rotas sem origem, ~7 s de rotas fantasma que expiram sozinhas, rede em silencio ~16 s; relancar S2 e S1 -> streams voltam (seq novo aceite)
T14 Reinicios do O5:   3 ciclos de matar/relancar O5 -> custos 0.5-1.4 ms sem perda espuria, todas as streams chegam
T15 Failover medido:   captura no C3 (tcpdump) + 3 mortes do O7: buracos de video1 = 1.72, 1.52, 2.02 s (media 1.75 s); video4 (via S2) sem buraco.
                       Imediato (alternativa viavel): 0.9 s. Cadeia O5/O6 a dependerem do O7: 1.5-2.0 s (limitado pelo periodo do ADVERT, 2 s). Baseline sem extra: ~3.2 s.
                       Defeito encontrado e corrigido: ciclo O5<->O6 no failover (buraco ate ~10 s) -> DUAL com distancia viavel (FD) em vez do custo atual.
T16 REJOIN so apos 10 s: no BASE, matar O5 -> nos terminais de C4/C5: "sem nenhum vizinho vivo: espero 10 s de silencio total..." e so ~10 s depois "MORTE CATASTROFICA ... peco vizinhos novos"; no B (--trace) chega 1 REJOIN de cada.
                       Medido (sim): REJOIN 10.0-10.2 s apos a morte, buraco ~10.3 s. Com --sem-rejoin nos clientes: nunca contactam o B (ficam sem stream).
                       Opcional (latencia subita, so fiz em sim): ./netem.sh O3 3000 no C1 e nos vizinhos -> 0 REJOIN falsos (limite do CAIU falso fica entre 1 e 2 s; o REJOIN so atua apos 10 s).
T17 CENARIO DENSO:     (1) matar B e relancar com  TOPO=fig1_denso ./lancar.sh B --trace ; reiniciar TODOS os nos (S1 S2 O2 O3 O5 O6 O7 C1..C5); correr  python3 ott.py arvore --topology cenarios/fig1_denso.json
                       (2) matar O5 -> C4/C5 mudam de pai sozinhos (O3/O7), SEM nenhum REJOIN no B; esperado (sim): buraco <= 4,4 s so em video3 do C4
                       (3) relancar O5, depois matar O7 -> C2 passa para O6 (C2-O6) e C5 para O5; esperado <= 4,4 s; B sem REJOIN
                       (4) matar O2 -> S1 sai por O3 (S1-O3); esperado <= 2,4 s. Matar O3 ou O6: <= 1 s
                       (5) matar O2 e 2 s depois O7 -> recupera sem bootstrapper (<= 4,6 s)
                       Para cada: contar linhas "REJOIN" no terminal do B (tem de ser 0) e guardar o maior buraco: pcap_resumo --buracos 1.5 (captura no cliente afetado).
                       Contraste para o relatorio: mesma morte do O5 no BASE = 2 REJOIN e ~10 s de buraco; no DENSO = 0 REJOIN.
T18 Copia unica:       captura no S1 (tcpdump -i any -n -w /home/core/captura_S1.pcap udp port 5000): so o C1 a ver video1; depois os 5 clientes. O S1 emite o mesmo numero de DATA/s nos dois casos
                       (sim: 10/s com 1 ou 5 clientes; a arvore com 5 clientes tem 10 ligacoes, unicast precisaria de 18). Ver DATA por segundo com pcap_resumo.
T19 Datagrama grande:  no S1 em MODO=video, emitir com  pkt_size=2000  -> o S1 imprime UMA vez "datagrama de ... B > 1400 B descartado" e nao chega vídeo; com pkt_size=1316 funciona.
T20 Saida ordenada:    no terminal de um no escrever  quit  (NAO Ctrl+C): o no avisa os vizinhos (BYE) e sai. Os vizinhos escrevem "X avisou que vai sair (BYE): reencaminho ja" e mudam de pai em ms,
                       sem esperar os 3 s do CAIU. Ctrl+C continua a ser um crash (sem BYE) -> comparar as duas formas no mesmo no (ex. O7 no DENSO, captura no C2/C3 com pcap_resumo).
                       Esperado (sim): DENSO O7: buraco 0.4 s com quit vs 4.4 s com Ctrl+C; BASE O7 (C2 isolado): 0.2 s e REJOIN imediato (sem os 10 s de confirmacao) vs 10.3 s.
                       No B (--trace) continua a chegar so o REJOIN dos nos isolados, nunca nada durante o funcionamento normal.
T21 Cenario 1 (guiao): servidor - intermedio - 2 clientes. No B:  TOPO=cenario1_core ./lancar.sh B --trace ; arrancar S1 (o lancar.sh ja usa 10 DATA/s), O2, C1, C2 (SO_S1=1 ./lancar.sh C1 ; C2 como sempre; so correm estes 4 nos).
                       Verificar: arvore --topology cenarios/cenario1_core.json ; O2 replica para C1 e C2 (o S1 so envia uma copia); matar C1 -> C2 continua; relancar C1 -> volta.
T22 Cenario 2 (guiao): servidor - central(O2) - superior(O3)/inferior(O7) ligados entre si - C2(no O3) e C1(no O7). TOPO=cenario2_core ./lancar.sh B --trace ; arrancar S1, O2, O3, O7, C1 (SO_S1=1), C2 (6 nos).
                       Caminho alternativo: no O2 (2.a shell)  ./netem.sh O7 perda 100  (buraco negro O2->O7) -> o O7 passa a receber pelo O3 (O2-O3-O7); C1 corta ~1-3 s e continua; sem REJOIN no B.  ./netem.sh O7 limpar -> volta ao caminho direto.
T23 Sem clientes:      arrancar so B, S1, S2 e os intermedios (nenhum cliente): "rotas" mostra as rotas INATIVAS em todos os nos; tcpdump num intermedio -> so ADVERT/HELLO, zero DATA e zero ACTIVATE. (Guiao: "nao havendo clientes, as rotas existem mas estao inativas, nao havendo trafego".)
T24 Video de ficheiro: FICHEIROS=1 MODO=video ./lancar.sh S1 ; FICHEIROS=1 ./video.sh emitir S1  (le TP2/v1_hd.ts e v2_hd.ts em ciclo, so reenvia sem descodificar; datagramas de 1316 B; os .mp4 so se nao houver .ts) ; ./video.sh ver video1 num cliente.
                       (Guiao Etapa 4: "servidor capaz de ler o video de um ficheiro e envia-lo em pacotes numerados".)
T25 Regra de conhecimento (auditoria): python3 -m unittest tests.test_separacao_conhecimento -v  (18 testes). Prova que nenhum no nem o bootstrapper conhece/usa a arvore de distribuicao: core.py so importa collections e wire; `node` nao aceita --topology; nenhuma mensagem leva caminhos (descodificar e recodificar da os mesmos bytes); o B nao guarda nada e depois do arranque so recebe REJOIN; estado()/arvore so leem e nao mudam o comportamento da rede.
T26 CENARIO DENSO3 (todos os nos >= 3 vizinhos): matar B e relancar com  TOPO=fig1_denso3 ./lancar.sh B --trace ; reiniciar TODOS os nos (S1 S2 O2 O3 O5 O6 O7 C1..C5); python3 ott.py arvore --topology cenarios/fig1_denso3.json ;
                       em cada no, `vizinhos` deve listar >= 3 vizinhos. Mortes (Ctrl+C), captura no cliente afetado (pcap_resumo --buracos 1.5) e contar linhas "REJOIN" no B (tem de ser 0):
                       esperado (sim, buraco maximo): O7 ~1,0 s | O5 ~2,3 s | O2 ~1,1 s | O3 ~0,1 s | O2 e 2 s depois O7 ~1,1 s  (no denso eram 4,4 / 4,4 / 2,4 / 1,0 / 4,6 s).
                       Custo (trade-off): mais HELLO por segundo (sim: 14,8 -> 30,6 na rede). Sim: python3 -m unittest tests.test_fig1_denso3 -v
T27 Ciclos:            python3 -m unittest tests.test_ciclos -v   (simulacao). Triangulo S1-X-Y-Z: matar o X -> Y vai ao S1 e Z por Y, sem ciclo (de 0,1 em 0,1 s ninguem se escolhe mutuamente); no denso3 nenhuma morte cria ciclo na arvore.
                       No CORE (denso3): apos cada morte, `arvore` (logo e 10 s depois) tem de mostrar cada stream como ARVORE (cada cliente uma so vez, ninguem pendurado em si proprio).
T28 Comando stats:     num CLIENTE (ex. C3): escrever  stats reset  ; noutro terminal matar o O7 (Ctrl+C) ; depois de o video voltar escrever  stats  ->
                       "maior intervalo" ~ o buraco (comparar com pcap_resumo --buracos), "duplicados=0", "perdidos" = so os do buraco. Repetir com  quit  no O7: maior intervalo ~0,1 s.
                       (So visualizacao: os nos nao reagem ao stats; `stats` so existe/mostra algo em clientes.)
T29 Valores esperados dos cenarios (SIMULACAO: python3 comparar_cenarios.py; 10 DATA/s; pior buraco em qualquer cliente / contactos ao bootstrapper):
                       morte        base              denso        denso3
                       nenhuma      0,10 / 0          0,10 / 0     0,10 / 0
                       O2           30,1 sem fim / 0  2,41 / 0     1,10 / 0   (CORE medido no C4: 1,01 s)
                       O3           10,2 / 1          1,01 / 0     0,10 / 0
                       O5           10,3 / 2          4,41 / 0     2,31 / 0   (CORE medido no C4: 2,33 s e 2,73 s)
                       O6           10,2 / 1          1,00 / 0     0,90 / 0
                       O7           10,3 / 1          4,41 / 0     1,00 / 0   (CORE medido: 1,01 s no C3 e 0,91 s no C5; com o codigo final 2,46 s no C3: ver T31)
                       O2+O7        30,1 sem fim / 1  4,61 / 0     1,10 / 0
                       Base: o O2 e o unico vizinho do S1 (partição real); cliente com 1 vizinho espera 10 s e faz REJOIN. Medido no CORE (denso3): O7, O5 e O2 (acima) e O3+O6+O7 mortos (isolam o C2): REJOIN em 10,3 s com `sugiro: O2, O5, S1, S2`.
                       Os restantes (O3, O6, O2+O7) ficam validados pela simulacao (215 testes) e opcionalmente no CORE.
T30 ABR (opcional; so validado na SIMULACAO, tests/test_abr.py: com 15% de perda desce a SD em 1,3-7,3 s (mediana 3,3 s, 12 sementes) e volta a HD pelo menos 15 s depois de a perda acabar; no CORE nao foi medido):
                       num cliente (ex. C1, que ja pede video1): escrever  abr video1 video2  (video1 = "HD", video2 = "SD"; os dois vem do S1).
                       `arvore` -> ver o pai P do cliente. No terminal do P:  ./netem.sh C1 perda 15  -> no C1 aparece  "ABR [video1<->video2]: video1 -> video2 (perda ..% >= 10%)"  em poucos segundos;
                       depois  ./netem.sh C1 limpar  -> ~15 s mais tarde "video2 -> video1 (... subida para HD)".  `abr` mostra o estado; `abr off` desativa.
T31 Morte do O7 com o codigo final (denso3): na consola do C3  stats reset ; Ctrl+C no O7 ; ~15 s depois  stats  no C3.
                       Medido (CORE): video1 com buraco de 2,46 s (23 pacotes, duplicados=0) numa corrida e 1,01 s noutra: depende da alternativa que o C3 escolhe primeiro (O5: ~1 s; O6, que tambem dependia do O7, so da o O7 por morto aos 3 s: ~2,5-3 s).
                       SIMULACAO (12 sementes, jitter 0,4 ms): 0,9 s ou 3,3 s, mediana 3,3 s; o codigo anterior da o mesmo (nao piorou).
T32 Morte tripla O3+O6+O7 (REJOIN e REJOIN alargado): relancar o O7, `stats reset` no C2, C3 e C5; Ctrl+C no O3, O6 e O7 em menos de 5 s; esperar ~25 s.
                       C2 fica isolado: "MORTE CATASTROFICA ..." e REJOIN no B com `sugiro: O2, O5, S1, S2`. C3/C5 tem o O5 vivo mas sem caminho: apos 10 s "SEM ROTA ha 10 s para video1 ..." e REJOIN no B
                       (mortos O6, O7; `sugiro: S2, O2, S1`). Medido (CORE): C2 10,08 s, C3 13,00 s, C5 recuperou, duplicados=0; depois de relancar os 3 nos `arvore` mostra as 4 streams sem ciclos (C2, C3, C5 ficam ligados ao S1).
                       Sem o REJOIN alargado (--sem-rejoin-alargado) o C3/C5 ficam sem video1 (SIMULACAO: >40 s mudos); --sem-rejoin desliga as duas formas.
T33 Estrategia 1 (.Mjpeg do livro): todos os S* e C* com MODO=mjpeg (MODO=mjpeg ./lancar.sh S1 ; S2 ; C3 ...), os S* leem media/movie.Mjpeg (20 fps, em ciclo) e enviam cada frame fragmentada; no C3, num SEGUNDO terminal do no:
                       export DISPLAY=:0 XDG_RUNTIME_DIR=/tmp/runtime-root ; mkdir -p $XDG_RUNTIME_DIR ; chmod 700 $XDG_RUNTIME_DIR ; MJPEG=1 ./video.sh ver video1   (antes, num terminal da VM: xhost +local:)
                       Sem janela: python3 mjpeg_player.py 9991 --sem-janela --stats 2  (completas sobe ~40 em cada 2 s). Matar o S1 (Ctrl+C) e relancar com MODO=mjpeg: o video volta logo (o leitor recomeca a numeracao). Medido (CORE): OK.
T34 Extras de resiliencia (simulacao): python3 -m unittest tests.test_extras_nucleo tests.test_mjpeg -v  (33 testes: ADVERT infinito + veneno inverso, FD que nao recomeca, margem absoluta, REJOIN alargado, Mjpeg).
                       Desligar cada extra: --sem-custo-infinito | --hist-abs-ms 0 | --sem-rejoin-alargado | --sem-rejoin.
T9  Wireshark:         captura no C3 (so tem o vizinho O6): numa shell extra  tcpdump -i any -n -w /home/core/captura_C3.pcap udp port 5000 ;
                       relancar o C3 a meio; depois  python3 pcap_resumo.py /home/core/captura_C3.pcap --topology cenarios/fig1.json [--tudo]
                       (le o .pcap e descodifica HELLO/ACK, ADVERT, ACTIVATE, DATA; ACK diz a que mensagem responde; mostra o maior buraco de DATA)
                       Medido: ACTIVATE refresca de 3 s em 3 s com ACK em 1 ms; ADVERT de 2 s em 2 s (seq+1); arranque do cliente: REGISTER->ACTIVATE em 2 ms,
                       primeiro DATA 90 ms depois (periodo de emissao); buraco total 1.21 s, dos quais ~1.1 s sao o relancamento manual do no.

## 3. O que mostrar na demonstracao
- Rota/arvore visivel a qualquer momento (T1/T2); cada no so conhece os vizinhos diretos (Etapa 3: so ele e o seu pai).
- Latencia 500 ms-1 s nao mata nos (T6) e nao ha excecoes nos terminais.
- Multi-streaming: varios clientes e varias rotas ao mesmo tempo (T3); video real (T8/T24) e Estrategia 1 com o movie.Mjpeg (T33).
- Mortes: O7 (T31), O5/O2 (T26), tripla com REJOIN e REJOIN alargado (T32); `stats` no cliente (T28).
- Justificar trade-offs (UDP vs TCP, ADVERT periodico, metrica, srtt, keepalive, DUAL, ADVERT infinito).

## 4. Para o relatorio
Numeros da SIMULACAO (rotulados como tal no relatorio): recuperacao ~1 s com extra vs ~3-4 s sem; HELLO+ACK -35% (controlo total -30%);
0 mortes falsas ate 2,5 s de latencia estavel (num salto subito o limite do CAIU falso e 1-2 s, mas o REJOIN so atua apos 10 s: 0 REJOIN falsos com saltos de 2/3/5 s);
failover so reencaminha, a morte so ao fim de 3 s; REJOIN 10.0-10.2 s apos a morte catastrofica.
Rotas fantasma: 12 s -> 0 s; 0 ciclos e 0 clientes sem video em 324 cenarios aleatorios de mortes (144 + 72 + 108 com 3% de perda).
Bootstrapper: BASE = 0 contactos sem falhas e so 1-2 quando um cliente perde o unico vizinho; DENSO = 0 em qualquer morte simples ou dupla (O2+O7).
Copia unica no servidor: 10 pacotes/s com 1 ou 5 clientes; arvore de 10 ligacoes vs 18 em unicast (-44%).
Testes: 215 na simulacao (ciclo O5<->O6, perdas espurias, latencia subita, cenario denso, no-transit, copia unica, tamanho do datagrama, extras de resiliencia, Mjpeg).
Medido no CORE (codigo final): O7 2,46 s; morte tripla C2 10,08 s, C3 13,00 s; Mjpeg com janela e recuperacao apos reiniciar o S1.
