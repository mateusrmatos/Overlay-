# Roteiro de testes no CORE (Figura 1, multi-stream)

Streams: S1 -> video1, video2 | S2 -> video3, video4.
Clientes: C1 {1,3} · C2 {1,2} · C3 {1,4} · C4 {2,3} · C5 {1,2,3,4}.
Pontos unicos de falha esperados (um so vizinho): C2-O7, C4/C5-O5, C3-O6.

## 0. Preparar (uma vez)
Na VM do CORE:  cd /home/core/Overlay-/TP2/ott && git fetch && git checkout miguel-extras && git pull
(ou copiar a pasta TP2/ott do Mac). Correr os testes da simulacao:  python3 -m unittest discover -s tests  (60 OK).

## 1. Arrancar (um terminal por no; o CORE abre-os com duplo clique)
B primeiro, depois S1, S2, O2 O3 O5 O6 O7, depois C1..C5:      ./lancar.sh B --trace     ./lancar.sh S1     ./lancar.sh O5 ...
Qualquer no aceita comandos escritos no terminal (help, rotas, vizinhos, watch, leave, switch, trace, quit).

## 2. Testes (marca OK/falhou e guarda o output para o relatorio)
T1  Arvore:            python3 ott.py arvore --topology cenarios/fig1.json   (de qualquer no; mostra a arvore ativa de cada stream)
T2  Rotas de um no:    python3 ott.py rotas --topology cenarios/fig1.json O6 C3
T3  Todos recebem:     clientes mostram "DATA [videoN]" das suas streams (T1 tem de mostrar cada cliente na arvore)
T4  Morte de no:       kill do O7 (fechar o terminal / Ctrl+C) -> C3/C1 mudam de pai em ~1 s; C2 fica sem stream (ponto unico)
T5  Regresso:          voltar a lancar O7 -> volta a ser anunciado, rotas melhores regressam sem oscilar (ver T1)
T6  Latencia:          ./netem.sh O7 500   (e 1000)   -> NINGUEM pode ser dado como CAIU; stream continua; ./netem.sh limpar
                       (netem.sh NUNCA foi testado com tc a serio: se falhar, DRY=1 ./netem.sh O7 500 mostra os comandos)
T7  Sem oscilacao:     com 500 ms em O7, as rotas nao mudam em loop (contar linhas "failover" nos terminais)
T8  Video real:        MODO=video ./lancar.sh S1 (e S2, O*, C*) ; ./video.sh emitir S1 ; ./video.sh ver video2
                       (MODO=video tem de ser usado em TODOS os S* e C*; os C* abrem um player por stream)
T10 Perda (netem):     no O7: ./netem.sh O6 perda 20  -> O6 muda video1 de O7 para O5 uma so vez (custo O7 sobe, sem CAIU); ./netem.sh O6 limpar -> volta ao O7 (~20 s depois, uma so vez)
T11 Buraco negro:      no O7: ./netem.sh O6 perda 100 -> suspeita 0.9 s, failover ~1.2 s (ADVERT novo do O5), CAIU 3.2 s; video congela ~1 s; limpar -> O7 volta a vizinho e a origem
T9  Wireshark:         captura numa ligacao do O5: ver HELLO/ACK, ADVERT, ACTIVATE e DATA (UDP, porta 5000)

## 3. O que o professor quer ver (do que nos disse)
- Rota/arvore visivel a qualquer momento (T1/T2); cada no so ve o antecessor (Etapa 3 fechada).
- Latencia 500 ms-1 s nao mata nos (T6) e nao ha excecoes nos terminais.
- Multi-streaming: varios clientes e varias rotas ao mesmo tempo (T3).
- Justificar trade-offs (UDP vs TCP, ADVERT periodico, metrica, srtt, keepalive, DUAL).

## 4. Para o relatorio / defesa
Numeros prontos da simulacao: recuperacao ~1 s com extra vs ~3-4 s sem; HELLO+ACK -35% (controlo total -30%);
0 mortes falsas ate 2,5 s de latencia; failover so reencaminha, a morte so ao fim de 3 s.
