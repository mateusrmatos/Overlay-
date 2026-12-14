# Inventario de extras e plano de marcacao no relatorio (ESR TP2, grupo 42)

Regra do relatorio: percorrer o guiao ponto a ponto. Em cada ponto, a solucao base fica descrita normalmente; sempre que
fizemos algo DIFERENTE ou MELHOR do que o guiao pede, aparece uma CAIXA DESTACADA com a marca ★ (cor propria) e quatro campos fixos:
  1. Abordagem habitual (o que o guiao sugere / o que faria uma solucao normal)
  2. O que fizemos de diferente
  3. Trade-offs (o que ganhamos, o que custa, o que ficou de fora)
  4. Ganho medido (numero, teste ou captura que o prova)
No fim, uma tabela-resumo "Extras ★" liga cada caixa ao item de avaliacao que reforca. So conta se o professor souber que e extra,
souber porque, e vir o numero: por isso nenhum extra entra sem os quatro campos.

Legenda: [B] = melhor forma de fazer um ponto da BASE (conta como qualidade de implementacao);
         [E] = extra dentro de uma etapa do guiao;  [F] = extra FORA do guiao (familia "resiliencia / falhas").

## A. Melhor forma de fazer a base [B]
| # | O que fizemos | Abordagem habitual | Trade-off | Evidencia |
|---|---|---|---|---|
| B1 | Tudo em UDP; ACK, retransmissao e RTO proprios para o controlo | TCP para controlo + UDP para dados | Mais codigo nosso; em troca um so socket, sem handshakes, estado da ligacao decidido por HELLO (nao pelo TCP) | wire.py, test_marco1, test_robustez |
| B2 | Metrica = atraso medido (RTT/2, SRTT RFC 6298, alfa 1/8) | N.o de saltos | Mede-se, logo ha ruido e custo de sondas; em troca escolhe o caminho certo quando as ligacoes sao desiguais | A/B: saltos 19.8 ms medio / 50 ms pior vs RTT 12.2 / 17 ms com uma ligacao degradada |
| B3 | Histerese de 15% na troca de pai | Trocar sempre que ha melhor | Pode ficar num caminho ligeiramente pior; em troca nao oscila | Arvore estavel 30 s apos regresso do O7 (CORE) |
| B4 | Viabilidade tipo DUAL com distancia viavel (FD) no failover | Escolher a melhor alternativa atual | Alternativa mais conservadora; em troca sem ciclos | Ciclo real O5<->O6 (10.8 s de buraco) achado, corrigido, teste de regressao |
| B5 | Estado "soft": ACTIVATE refrescado de 3 s, expira ao fim de 3 refreshes | Teardown explicito | Trafego de refresh; em troca nao ha estado preso se um cliente morre | Captura: refresh 3.0 s com ACK 1 ms |
| B6 | ADVERT inundado com seq + custo acumulado, dedupe, sem reenviar para tras | (e o que o guiao pede) | — | Captura Wireshark: seq+1 de 2 s em 2 s |
| B7 | Bootstrapper sem estado (tabela estatica nome->vizinhos), nunca calcula rotas | Controlador que calcula tudo | Nao ha rotas otimas globais; em troca sem ponto central de decisao em funcionamento | Auditoria em sim: B so e contactado quando um no fica sem vizinhos |
| B8 | Replicacao em arvore: uma copia por RAMO | Uma copia por cliente (unicast) | — | 10 ligacoes vs 18 (-44%); S1 emite 10 pkt/s com 1 ou 5 clientes |
| B9 | Nucleo sem I/O (eventos -> acoes) + simulador determinístico | Testar so no CORE | Mais estrutura; em troca testes repetiveis e achados de bugs | 182 testes na simulacao |
| B10| Sem clientes: rotas inativas e 0 trafego de dados | (guiao exige) | — | T23: so ACK/HELLO/ADVERT; teste automatico |

## B. Extras dentro das etapas do guiao [E]
| # | Etapa | Extra | Abordagem habitual | Trade-off | Evidencia |
|---|---|---|---|---|---|
| E1 | 1 (abandono) | BYE: saida ordenada com `quit` (Ctrl+C continua a ser crash) | Detetar so por silencio | +1 mensagem; sem ACK (enviado 2x) | CORE: 0.10 s sem perder pacotes vs 1.1-2.9 s num crash |
| E2 | 1 (monitorizar) | Dados como keepalive nas arestas ativas | HELLO periodico em todas as ligacoes | A deteção assenta nos dados (so em arestas ativas) | -35% HELLO+ACK (controlo total -30%); falha detetada em ~1 s |
| E3 | 2 (metrica) | Penalizacao por perda (ETX + 200 ms*perda), `--sem-perda` | So atraso | Perda so medida nos HELLO; com 5% nao muda de caminho (limite assumido) | A/B: com 20% de perda 478/600 pkts vs 600/600 |
| E4 | 2 (rotas) | Failover "suave": suspeita aos ~1 s so reencaminha; a morte so aos 3 s | Esperar o CAIU | Pode reencaminhar sem necessidade; em troca corte curto | Failover medido 1.75 s (media) vs ~3.2 s baseline |
| E5 A Etapa 3 fica coberta por isto e pelo modo de teste (cada no regista de quem recebe cada DATA); nao ha mensagem PING: uma mensagem que acumula o caminho entregaria o percurso completo a quem a recebe (o cliente), contra a regra de conhecimento adotada (ninguem sabe a arvore) PING com log | Porta de estado em cada no | Saidas T1/T2 |
| E6 | 4 (streaming) | Video real (FFmpeg, MPEG-TS) de ficheiro, reenviado sem descodificar; players por stream; ABR HD/SD (extra E6b, ver abaixo) | movie.Mjpeg | Nao e o codigo do livro (Estrategia 2: confirmar) | T8, T24; v1_hd.ts/v2_hd.ts a 1316 B |
| E6b| 4 (streaming) | ABR: o cliente (`--abr HD:SD:PORTA` ou comando `abr`) desce de HD para SD com perda >= 10% (janela de 2 s) ou 2,5 s sem pacotes e sobe depois de 15 s estavel (espera cresce se falhar) | Uma so qualidade fixa | Decisao so local (perda medida pelo n.o de sequencia); duas streams do mesmo servidor ocupam rede | SIMULACAO (tests/test_abr.py): com 15% de perda desce em 1,3 s; sem perda nunca troca; 17 s depois de a perda acabar volta a HD. CORE: por medir (T30) |
| E7 | 4 (streaming) | Protecao: datagrama > 1400 B descartado com aviso | Deixar o IP fragmentar | Perde-se o pacote grande | test_tamanho_datagrama |
| E8 | topologia | Importador do XML do CORE (atrasos e caminhos reais); cenarios 1, 2 e 3 sobre o mesmo underlay | Desenhar a mao | — | cenario{1,2}_core.json, T21/T22 |
| E9 | topologia | Cenario denso (+6 ligacoes): sem pontos unicos de falha; N>=3 nos intermedios | So a Figura 1 | Mais ligacoes = mais HELLO | CORE: O7 1.1-2.9 s, O5 2.3 s, O2+O7 1.8 s, sempre 0 REJOIN |
| E10| geral | `--no-transit` estrito (cliente nunca anuncia nem reencaminha) | — | Em partição o cliente nao serve de ponte | test_no_transit (falha no codigo antigo) |
| E11| topologia | Cenario denso3: TODOS os nos com >= 3 vizinhos (N=3 sugerido pelo guiao), 27 ligacoes, mesmo underlay (`TOPO=fig1_denso3`) | Parar no denso (>= 2 vizinhos) | Mais ligacoes = mais controlo: HELLO/s na rede 14,8 -> 30,6 (sim) | Sim (buraco maximo, denso -> denso3): O7 4,41 -> 1,00 s; O5 4,41 -> 2,31; O2 2,41 -> 1,10; O3 1,01 -> 0,10; O2+O7 4,61 -> 1,10; sempre 0 REJOIN. CORE: O7 1,01 s (C3) e 0,91 s (C5), O5 2,3-2,7 s (C4), O2 1,01 s (C4); O3+O6+O7 mortos: REJOIN do C2 em 10,3 s (`sugiro: O2, O5, S1, S2`) |
| E12| 4 / testes | Comando `stats` no cliente: recebidos, perdidos, duplicados, fora de ordem, maior intervalo e ultimos buracos por stream (usa o n.o de sequencia dos DATA; SO VISUALIZACAO) | Medir so com tcpdump + analise depois | Contadores em memoria; nao mudam o protocolo | Bate com o buraco medido nos logs (teste); 0 duplicados apos a morte do O7; consultar/zerar `stats` deixa o trace da rede identico |
| E13| testes | Teste de ciclos: de 0,1 em 0,1 s, seguir o pai de cada no ate ao servidor e nunca repetir um no (triangulo + denso3, mortes simples e duplas) | So verificar que o video volta | Teste pesado de manter | Com a condicao DUAL desligada de proposito: ciclo Y<->Z durante 3 s e clientes 6,4 s sem video; com ela: 0 ciclos e 1,1-2,2 s |

## C. Extras FORA do guiao: familia "resiliencia / falhas" [F]  (o guiao nao fala de mortes)
Ideia a transmitir: uma escada em que cada degrau so atua se o anterior nao chega, e o bootstrapper so aparece no ultimo.
 L0 metrica continua (ADVERT 2 s, troca se >=15% melhor) -> L1 suspeita ~1 s (reencaminha) -> L2 CAIU aos 3 s -> L3 rota expira (6 s) -> L4 REJOIN.
| # | Extra | Porque nao e o que um trabalho normal faz | Trade-off | Evidencia |
|---|---|---|---|---|
| F1 | REJOIN: morte catastrofica (no sem NENHUM vizinho vivo) pede vizinhos ao bootstrapper; so nesse caso; o B so sugere nos de transito (os clientes `Cn` vem marcados `no_transit` na configuracao estatica: no denso3, o REJOIN do C2 passou de 8 sugestoes com 4 clientes para O2, O5, S1, S2) | Ninguem trata o no isolado | Toca no B depois do arranque (o grupo recebeu confirmacao de que e valido, sem resposta escrita); flag `--sem-rejoin` | BASE: 1-2 REJOIN em mortes de O3/O5/O6/O7; DENSO: 0 |
| F2 | Confirmacao de 10 s de silencio total antes do REJOIN | Pedir logo ao B | Recuperacao catastrofica ~10 s | Salto de latencia 2/3/5 s: 0 REJOIN falsos (antes: 1 falso com 8-20 s de buraco) |
| F3 | BYE salta a confirmacao (saida certa nao e latencia) | — | — | BASE O7: 0.2 s (REJOIN imediato) vs 10.3 s |
| F4 | Estudo morte vs latencia: ate 2.5 s estaveis nao ha CAIU; salto subito limite 1-2 s | Timeout fixo sem analise | Timeout fixo (3 s): "timeout que aprende" fica como trabalho futuro | latencia 1-5 s: entrega completa |
| F5 | Falhas multiplas e partição real (O7+O5; O2+O7; S1+S2): comportamento definido e testado | So morte unica | Clientes nunca sao reles (no-transit) | T12, T13, 6a-6c, cenario denso |
| F6 | Rotas fantasma: S1/S2 mortos -> rotas expiram sozinhas e voltam com seq novo | — | ~7 s de rotas fantasma | T13 |
| F7 | Perda espuria eliminada (sondas a vizinho morto nao contam) e mensagem contraditoria corrigida | — | — | test_perda_sondas (19% espurios no CORE antes) |
| F8 | Ferramentas: `pcap_resumo` (buraco por destino/stream de qualquer origem), `netem.sh`, `experiencias.py`, `comparar_cenarios.py` (base/denso/denso3) | Olhar para logs | — | todas as medidas de CORE |
| F9 | Prova automatica da regra de conhecimento (18 testes, T25, verificados por mutacao): nenhum no nem o bootstrapper sabem a arvore | Afirmar que nao se faz batota | So a configuracao estatica (vizinhos e papeis) e guardada no B | tests/test_separacao_conhecimento.py |
| F10| Manual de execucao (so para mostrar na defesa), roteiro de testes e roteiro de demonstracao | — | — | MANUAL_EXECUCAO.pdf, ROTEIRO_TESTES.md |

## D. Riscos e limites a ASSUMIR no relatorio (nao esconder)
- REJOIN toca no bootstrapper depois do arranque: o grupo recebeu confirmacao de que e valido (sem resposta escrita do professor); `--sem-rejoin` e a rede de seguranca; mostramos as duas variantes.
- Estrategia 2 de streaming (FFmpeg/MPEG-TS) em vez do movie.Mjpeg: por confirmar (principal risco em aberto); plano B = fragmentacao + modo Mjpeg (~2 h).
- Um crash custa 1-4 s (so a saida anunciada e instantanea); com 5% de perda a metrica nao muda; timeout de morte fixo (3 s); DATA so tem n.o de sequencia (sem relogio);
  sem o B a rede ja a correr continua mas nos novos nao entram; folhas da Figura 1 tem 1 vizinho (o denso cobre o N>=2).
- Rotas fantasma em ciclo (ate 6 s): se um servidor fica isolado (ex.: O5+O7 isolam o S2), os nos com rota para ele podem apontar uns para os outros (S1->O2->O3->S1) ate as rotas caducarem; sem fonte nao circula nenhum dado. Visto em 2 de 120 cenarios aleatorios da simulacao, sempre apos particao.
- REJOIN so trata o isolamento total: um no com um vizinho vivo mas sem caminho para a stream (CORE: C3/C5 sem video1 com O3+O6+O7 mortos, o O5 vivo) espera que a rede volte; alargar o REJOIN poria o B a ser contactado em mais casos.
- A histerese de 15 % e relativa: com custos de ~1 ms o ruido de decimas de ms provoca trocas de pai sem perda de pacotes (ACTIVATE novo + DEACTIVATE antigo no mesmo instante).
- Falhas encadeadas custam mais que um unico salto: O5 no denso3 = 2,3-2,7 s (um so salto ~1 s).

## E. REGRA DE CONHECIMENTO (ninguem sabe a arvore) -- a escrever com destaque no relatorio
O que cada parte SABE (e nada mais):
- No: os seus vizinhos diretos (nome, IP, porta; custo medido com HELLO/ACK); por stream, UM pai (origem = proximo salto), os seus filhos (destinos)
  e as alternativas (so vizinhos diretos); o custo acumulado do ADVERT e um numero (soma), nao um caminho. Nunca ve caminhos, nem nos de transito, nem a arvore.
- Mensagens: ADVERT = stream, servidor, seq, custo; ACTIVATE/DEACTIVATE = stream; DATA = stream, seq, payload; HELLO/BYE/REGISTER = nome; ACK = 4 bytes. Nenhuma leva caminhos.
- Bootstrapper: le a configuracao estatica do overlay: a tabela "nome -> vizinhos" e quais nos sao de ponta (clientes, `no_transit`), tudo do ficheiro de configuracao (o guiao permite-o). Nao guarda NADA do que recebe, nao sabe
  rotas, streams, clientes ativos nem a arvore. Depois do arranque so recebe REJOIN (nome do no isolado + nomes dos vizinhos mortos) e responde com vizinhos da tabela estatica.
  Guarda em tempo de execucao: um no que contacte o B depois do arranque com outra coisa que nao REJOIN levanta erro.
- `ott.py arvore` / `rotas`: ferramenta de OBSERVACAO externa (outro processo, outra porta: overlay+100, pergunta "STATUS" a cada no e desenha). Nenhum no a recebe, o
  protocolo nao tem mensagem STATUS, o core.py nem importa o modulo. `--sem-estado` desliga-a sem mudar nada na rede.
Prova automatica: tests/test_separacao_conhecimento.py (T25).
