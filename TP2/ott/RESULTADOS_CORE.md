# Resultados medidos no CORE (para o relatorio)

Medidos com tcpdump no cliente afetado + `pcap_resumo.py --buracos` (buraco por destino e stream, de qualquer origem).
Todos com `--keepalive`, todos os nos relancados depois do ultimo `git pull`.

## Cenario BASE (Figura 1 + S2)
| Experiencia | Resultado |
|---|---|
| Morte do O7, captura no C3 (3 mortes) | video1: 1.72 / 1.52 / 2.02 s (media 1.75 s); video4 (via S2) sem buraco |
| Morte catastrofica (cliente fica sem vizinhos), com REJOIN | REJOIN 10.0-10.2 s apos a morte; buraco ~10.3 s (sim); contacto ao B so nestes casos |
| Perda 20% (netem) O7->O6 | O6 muda video1 de O7 para O5 uma vez, sem CAIU; volta ~20 s depois, uma vez |
| Perda 100% (buraco negro) | suspeita 0.9 s, failover ~1.2 s, CAIU 3.2 s; ~1 s de congelamento |
| Latencia 500 ms / 1000 ms | ninguem e dado como CAIU; video continua |
| Falha dupla O7+O5 (2 s depois) | C2/C4/C5 recuperam por REJOIN; C1 perde video3 e C3 perde video1 (particao real) |

## Cenario DENSO (BASE + 6 ligacoes redundantes) — B arrancado com TOPO=fig1_denso
Arvore inicial: todos os clientes recebem as streams pedidas; as ligacoes novas sao usadas (ex. C1 recebe video1/video3 pelo O2).
| Experiencia | Resultado |
|---|---|
| Morte do O7 (no mais central, 7 vizinhos), captura no C3 | video4: 1.12 s; video1: 2.93 s; **0 REJOIN no B**; todos os clientes mantem as suas streams |
| Regresso do O7 | volta a vizinho; so alguns clientes mudam de pai (histerese 15%); arvore ativa estavel 30 s (so uma rota inativa do O3 se ajustou O5->O2) |
| Morte do O5, captura no C4 | video3: 2.32 s (O5 -> O3); video2: 0.11 s (sem corte); REJOIN no B: 0 (confirmado) |
| Morte dupla O2 (~42.7 s) + O7 (~45.2 s), captura no C2 | video2: 1.82 s (O7 -> O6); video1: 1.82 s (O2 morre, retoma por O7) e depois 1.31 s (O7 morre, C2 -> O6); depois disso maior buraco 0.12 s ate ao fim (72 s); REJOIN no B: 0 (confirmado) |

Notas para o texto:
- Contraste: a mesma morte do O5 no BASE isola C4/C5 -> 2 REJOIN e ~10 s; no DENSO 0 REJOIN e 2.3 s.
- Estabilidade > otimalidade: apos o regresso do O7 nem todos os clientes voltam ao caminho mais barato (histerese de 15%, custos ~1 ms).
- O S1 emite uma copia por RAMO da arvore (nao por cliente): 1 no BASE (S1 so tem uma ligacao), ate 2 no DENSO.

Resumo do contraste com o BASE: morte do O7/O5 no DENSO = 1.1-2.9 s e 0 contactos ao B; no BASE o cliente isolado espera ~10 s e contacta o B.
Pior caso medido no DENSO: 2.93 s (video1 no C3, morte do O7), 1.82 s na morte dupla O2+O7.

## Cenario DENSO3 (todos os nos >= 3 vizinhos, 27 ligacoes) — B arrancado com TOPO=fig1_denso3, servidores a 10 DATA/s
Arranque: o B registou os 12 nos (3 a 8 vizinhos cada) e `arvore` mostrou as 4 streams como arvores sem ciclos.
| Experiencia | Resultado |
|---|---|
| Morte do O7, captura no C3 (`pcap_resumo --buracos 1.5`) | video1: 1.01 s (origem O7 -> O5); video4 (via O6) sem buraco (0.11 s = intervalo normal); nenhum buraco > 1.5 s |
| Morte do O7, C5 (9.9 DATA/s) | 0.91 s |
| Morte do O5, C4 (`stats`) | video3: 2.73 s (volta por O2); video2: 0.11 s; perdidos=26, duplicados=0, fora-de-ordem=0; so apareceu o REGISTER do O5 relancado |
| Morte do O2, C4 (`stats`) | video2: 1.01 s (O2 -> O3); video3 sem buraco; perdidos=9, duplicados=0 |
| O3, O6 e O7 mortos (isolam o C2) | C2: buraco de 10.30 s (= 10 s de silencio total + resposta do B); B: `REJOIN de C2 (10.0.19.20); mortos: O3, O6, O7; sugiro: O2, O5, S1, S2` (so nos de transito); o C2 passa a receber video1/video2 diretamente do S1; duplicados=0, fora-de-ordem=0. Antes, o primeiro corte (O3) custou 1.11 s |
| Regresso dos tres nos | `arvore` volta a mostrar todos os clientes com as suas streams, sem intervencao |
| O2 e 2 s depois o O7, C3 | 0.40 s, duplicados=0. NAO conta como medida de failover: nao se registou o pai do C3 antes da morte (provavelmente ja estava no O5) |

Notas para o texto:
- Sem REJOIN observado no B nos testes do O7, do O5 e do O2 (no do O5 com o registo do B; nos do O7 e do O2 visto no terminal do B, sem captura guardada).
- O5: 2.32 s no DENSO e 2.33 / 2.73 s no DENSO3: no CORE nao melhorou (o C4 so tinha o O5 ativo e a recuperacao encadeia varios passos); o ganho do DENSO3 esta no O7 (2.93 -> 1.01 s) e no O2. Na simulacao: O5 4.41 -> 2.31 s. Intervalo a indicar: 2.3 a 2.7 s.
- Limite visto na morte tripla (codigo ANTERIOR ao REJOIN alargado; resolvido na seccao seguinte): o C3 e o C5 ficaram sem video1 (o C5 tambem sem video2) enquanto O3, O6 e O7 estiveram mortos: o O5, que continuou vivo, nao tem caminho para o S1. Como tem um vizinho vivo, nao fazem REJOIN (so o fazem quando ficam sem nenhum). Voltaram sozinhos quando os nos regressaram. Limite assumido.
- Trocas de pai sem nenhuma morte (C3, video1: O7 -> O5 aos 10.6 s e O5 -> O7 aos 16.6 s; video4: O5 -> O6 aos 6.8 s): cada troca e um ACTIVATE novo + DEACTIVATE antigo no mesmo instante, sem buraco. Os custos anunciados nao mudaram (0.7-0.8 ms contra 1.1-1.2 ms), logo a causa e o custo local da ligacao (SRTT, ruido de decimas de ms): hipotese coerente com os dados, nao provada. A histerese de 15 % e relativa.
- Apos a morte do O7 o `DEACTIVATE` ao O7 foi repetido 3 vezes sem ACK e abandonado (retransmissao 0.3 / 0.6 / 1.2 s).

## Codigo final (14 Dez 2026) — DENSO3 no CORE, servidores a 10 DATA/s, B com TOPO=fig1_denso3
Inclui ADVERT infinito + veneno inverso, FD corrigida, margem absoluta de 1 ms, REJOIN alargado e modo Mjpeg (todos os nos relancados depois do `git pull`).
| Experiencia | Resultado |
|---|---|
| `arvore` no arranque | 4 streams como arvores ATIVAS, sem ciclos; cada cliente recebe so as streams pedidas (ex. video1: S1>O3>{C1, O5>C5}, S1>O7>{C2, C3}) |
| Morte do O7, C3 (`stats`) | video1: buraco de 2,46 s, 23 pacotes perdidos (9,2 % da janela), duplicados=0, fora-de-ordem=0; o video voltou por O5. video4 (via O6): 0 perdidos. Corrida anterior (codigo anterior): 1,01 s |
| O3, O6 e O7 mortos em < 5 s, C2 | buraco 10,08 s (isolamento total: 10 s de silencio + resposta do B); B: `REJOIN de C2; mortos: O3, O6, O7; sugiro: O2, O5, S1, S2`; duplicados=0 |
| O3, O6 e O7 mortos, C3 e C5 (**REJOIN alargado**) | tem o O5 vivo mas sem caminho: pedido ao B ~2,9 s (C3) e ~3,0 s (C5) depois do do C2, com `mortos: O6, O7` e `sugiro: S2, O2, S1`; C3: video1 volta ao fim de 13,00 s (via S1), video4 1,82 s; duplicados=0; o C5 fez o mesmo pedido e na `arvore` final recebe video1 do S1 (o `stats` do C5 nao foi guardado). Antes ficavam sem video1 enquanto os tres nos estivessem mortos |
| `arvore` apos relancar os 3 nos | 4 streams completas, sem ciclos; C2, C3 e C5 ficam ligados diretamente ao S1 (vizinhos aprendidos no REJOIN); O3, O6 e O7 voltam como alternativas inativas |
| Mjpeg (Estrategia 1): S1, S2 e C3 com `MODO=mjpeg` | janela do ffplay com o video do livro a correr (20 fps, frames fragmentadas, remontadas no C3); 5 frames completas, 0 incompletas, 0 saltadas, 0 duplicados no primeiro teste sem janela |
| Mjpeg: S1 morto (Ctrl+C) e relancado | o video parou e voltou logo apos o relancamento, sem congelar (o leitor recomeca a numeracao das frames quando o servidor reinicia) |
Notas para o texto:
- A morte do O7 custa 1 a 3 s no C3 conforme a alternativa que escolhe primeiro: O5 (~1 s) ou O6, que tambem dependia do O7 e so o da por morto aos 3 s (~2,5 s, como na morte medida). O no nao sabe o caminho do vizinho (regra de conhecimento), por isso nao consegue distinguir. SIMULACAO (12 sementes): 0,9 s ou 3,3 s, mediana 3,3 s, tal como o codigo anterior.
- A simulacao previa 10,3 s (C2) e 12,7 s (C3/C5) para a morte tripla; o CORE deu 10,08 s e 13,00 s.
- Nao ha linhas proprias do ADVERT infinito no que foi guardado do CORE; so se observa na simulacao (tests/test_extras_nucleo.py).
- A linha "SEM ROTA ha 10 s para video1 ..." dos terminais do C3 e do C5 nao foi guardada; o que prova o REJOIN alargado e o pedido ao B (com mortos O6 e O7, sem o O3: o C3 e o C5 tinham o O5 vivo).
- ABR: nao medido no CORE (T30), so na simulacao.

## Saida ordenada (BYE) — CORE (T20, cenario denso, captura no C3)
O7 sai com `quit` (BYE) aos ~15.3 s: o C3 passa de O7 para O6 sem perder nenhum pacote.
| Stream | Ultimo DATA do O7 | Primeiro DATA do O6 | Frames | Buraco |
|---|---|---|---|---|
| video1 | 15.26 s | 15.36 s | 1445 -> 1446 | 0.10 s (= o intervalo normal entre pacotes) |
| video4 | 15.26 s | 15.36 s | 1297 -> 1298 | 0.10 s |
Mesmo no, mesmo cliente, por crash (Ctrl+C): video1 2.93 s e video4 1.12 s -> ~29x e ~11x menos corte. BYE enviado 2x a cada vizinho vivo (visto na captura).
Nota: so a saida ORDENADA ganha; um crash continua a custar 1-3 s (nao ha aviso).

## Saida ordenada (BYE) — previsao da SIMULACAO (o CORE foi ainda melhor: 0.1 s contra 0.4 s previstos)
Mesmo no, mesmo instante: `quit` (BYE) contra Ctrl+C (crash). Pior buraco de qualquer cliente/stream.
| No | DENSO crash | DENSO BYE | BASE crash | BASE BYE |
|---|---|---|---|---|
| O7 | 4.41 s | 0.41 s | 10.3 s (1 REJOIN) | 0.2 s (1 REJOIN, imediato) |
| O5 | 4.41 s | 0.31 s | 10.3 s (2 REJOIN) | 0.2 s (2 REJOIN, imediato) |
| O6 | 1.0 s | 0.2 s | 10.2 s | 0.2 s |
| O3 | 1.0 s | 0.1 s | 10.2 s | 0.2 s |
Com BYE o vizinho reencaminha em milissegundos (nao espera os 3 s) e, se ficar isolado, vai ao bootstrapper sem os 10 s de confirmacao: saida certa nao pode ser latencia.

## Cenarios 1 e 2 do guiao (mesmo underlay do CORE; so correm os nos usados)
| Experiencia | Resultado |
|---|---|
| Cenario 1 (S1-O2-C1,C2): arvore | video1 S1>O2>{C1,C2}; video2 so para C2 (quem o pede); o C1 tem a rota do video2 inativa; o S1 envia uma so copia |
| Cenario 1: C1 sai e volta (Ctrl+C / relancar) | rota do C1 desativada sozinha, o C2 nao e afetado; C1 regressa ao video1 sem intervencao |
| Cenario 2 (S1-O2-{O3,O7}, O3-O7, C2 no O3, C1 no O7): arvore | O2 central: O3 serve C2, O7 serve C1; ligacao O3-O7 de reserva (O7 recebe direto do O2) |
| Cenario 2: corte O2->O7 (netem perda 100%) | O7 passa a receber pelo O3 (caminho alternativo); C1 sem video **2.52 s**; C2 e video2 nao afetados; B sem REJOIN (esperado: o O7 fica vivo e liga ao O3; simulacao: `tests/test_correcoes_revisao.py`, 0 contactos ao B; no CORE basta ver que o terminal do B nao mostra `REJOIN`) |
| Cenario 2: fim do corte | O7 volta ao O2; sem buraco na troca (so 1 buraco em 107 s de captura) |

## Sem clientes e video de ficheiro (T23, T24)
| Experiencia | Resultado |
|---|---|
| T23 Sem clientes (cenario 2, so B, S1, O2, O3, O7) | todas as rotas INATIVAS com destinos=[]; captura no O3 (40 pacotes): so datagramas de 4 B (ACK), 7 B (HELLO) e 20 B (ADVERT); **0 DATA e 0 ACTIVATE** (guiao: "nao havendo clientes... nao havendo trafego") |
| T24 Video de ficheiros (cenario 1) | S1 le v1_hd.ts e v2_hd.ts (MPEG-2 640x360, em ciclo, so reenvia, `-c copy`, pacotes de 1316 B); 3 janelas de ffplay com imagem: C1 video1, C2 video1, C2 video2 |
Licao: descodificar video2.mp4 (H.264 720p) na VM ARM do CORE bloqueou o ffmpeg (93% CPU, 1 frame em minutos); reenviar ficheiros ja em MPEG-TS evita descodificar. Os .mp4 ficam como alternativa (conversao) para maquinas mais rapidas.
