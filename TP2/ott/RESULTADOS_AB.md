## A) Metrica: saltos vs atraso medido (RTT)

Latencia = soma dos atrasos reais das ligacoes do caminho escolhido (ms), por par (cliente, stream) pedido.

| Cenario | Metrica | Latencia media | Latencia maxima | Saltos medios |
|---|---|---|---|---|
| Figura 1 + S2 (atrasos do underlay) | saltos | 10.8 ms | 14.0 ms | 3.33 |
| Figura 1 + S2 (atrasos do underlay) | RTT medido | 10.8 ms | 14.0 ms | 3.33 |
| O2-O7 degradada para 40 ms | saltos | 19.8 ms | 50.0 ms | 3.33 |
| O2-O7 degradada para 40 ms | RTT medido | 12.2 ms | 17.0 ms | 3.75 |
| O6-O7 degradada para 40 ms | saltos | 13.8 ms | 50.0 ms | 3.33 |
| O6-O7 degradada para 40 ms | RTT medido | 11.0 ms | 16.0 ms | 3.42 |
| O2-O7 e O5-O7 a 40 ms | saltos | 19.8 ms | 50.0 ms | 3.33 |
| O2-O7 e O5-O7 a 40 ms | RTT medido | 12.7 ms | 20.0 ms | 3.92 |

## B) Metrica com perda vs so com atraso (--sem-perda)

Pacotes de video recebidos pelo C3 (video1) entre 90 s e 150 s (esperado 600 a 10 pacotes/s); media de 3 sementes.

| Perda na ligacao O6-O7 | So atraso | Atraso + perda | Caminho do video1 no C3 (so atraso / com perda) |
|---|---|---|---|
| 0% | 600 | 600 | S1 > O2 > O7 > O6 > C3  /  S1 > O2 > O7 > O6 > C3 |
| 5% | 570 | 570 | S1 > O2 > O7 > O6 > C3  /  S1 > O2 > O7 > O6 > C3 |
| 20% | 478 | 600 | S1 > O2 > O7 > O6 > C3  /  S1 > O2 > O3 > O5 > O6 > C3 |
