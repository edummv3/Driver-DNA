# Revisão de erros — 20/12/2026

Revisão do código do GitHub (`main`, commit `caa4cde`). A cópia do PC tem alterações
posteriores que ainda não estão no GitHub (plano `alvo.json`, voltas anuladas no
diagnóstico, dicionário SERVE, mínimo 159 kPa, nomes da garagem em português, cambagem
não repetida com temperaturas antigas). **Primeiro envia-se a versão do PC para o GitHub e
só depois se juntam estas correções.** Os ficheiros que mudam aqui são pequenos e em sítios
diferentes, por isso a junção deve ser simples; o `setup_completo.py` é o que pode precisar
de mais cuidado.

Testes: os 51 que já existiam passam; há 7 testes novos em `tests/test_revisao.py`
(58 no total, todos a passar). Cada teste novo falha com o código antigo.

## Erros corrigidos

| # | Gravidade | Ficheiro | O que acontecia | Correção |
|---|-----------|----------|-----------------|----------|
| 1 | Alta | `setup/engine.py`, `live.py`, `setup/setup_completo.py` | Ao fazer o relatório (e a cada volta guardada, no painel da app) a análise passava os setups de cada stint pela tabela de saltos com `observe()`. Se entre dois stints só um parâmetro tinha mudado, a diferença ficava gravada como **um clique**, mesmo que tivessem sido vários (p.ex. repartição 56,0 → 55,0 gravada como salto de 1,0 quando o jogo salta 0,5). A tabela passava a dizer "aprendido" com um passo errado. Além disso o fio da folha completa escrevia o `tabela.json` ao mesmo tempo que o aprendiz da garagem: um clique aprendido nesse intervalo podia perder-se. | A análise só regista os valores vistos (`registar()`), em memória. Só o aprendiz da garagem (cliques vistos um a um) escreve a tabela. É o que o próprio código já prometia para as sessões antigas. |
| 2 | Média | `recorder.py` | Com a app aberta o dia todo, parado na garagem ou nas boxes, a volta em curso guardava 60 amostras por segundo sem limite (centenas de MB por hora) e a volta seguinte era gravada com todo esse tempo parado lá dentro. | Parado nas boxes (menos de 0,5 m/s) a volta já está anulada: deixam de se guardar amostras. |
| 3 | Média | `sources/iracing.py` | O mesmo para os outros carros: na garagem não fecha volta nenhuma e as posições dos rivais (10 por segundo por carro) acumulavam-se até à volta seguinte, que ficava com um ficheiro enorme. | Só ficam os últimos 15 minutos de amostras dos rivais (a volta mais longa, Nordschleife, demora ~9 min). |
| 4 | Média | `recorder.py`, `setup/diagnose.py` | As 2 primeiras voltas (pneus frios) saem do diagnóstico e dos testes antes/depois pelo número da volta desde que o gravador abriu. Com a gravação automática a app fica aberta o dia todo: depois de cada paragem nas boxes as voltas frias já não eram tiradas e entravam na comparação de setups. | Cada volta passa a guardar `volta_stint` (conta desde a saída das boxes, a volta de saída é a 1). O diagnóstico usa-o; as voltas antigas continuam a usar o número antigo. |
| 5 | Baixa | `recorder.py`, `setup/engine.py` | Todas as voltas da mesma sessão da app têm a mesma hora (a hora a que a app abriu). O relatório dizia "setup do stint de 14:02" para um stint feito às 17:30. | Cada volta guarda também `feita_em` (hora da volta) e o início do stint usa-a. |
| 6 | Média (só noutros carros) | `setup/setup_completo.py` | A folha completa e a afinação depois de 5 voltas davam a barra traseira "+1 = mais macia" e a compressão rápida "+3 = menos amortecimento" fixos. É verdade no Corvette, mas noutro carro (ou sem ficheiro do manual) podia mandar o contrário do que o texto diz. | O sentido vem do ficheiro do carro (`stiffer`, `more_damping`). Sem essa informação a linha não aparece. No Corvette fica tudo igual. |
| 7 | Baixa | `setup/setup_completo.py` | O consumo de combustível usava todas as voltas, incluindo as de boxes (reabastecimento dá consumo negativo, paragens dão valores estranhos). | Só voltas limpas com consumo positivo. |

## Visto e sem erro

- Gravação automática (`live.py`): liga, grava e volta a ligar sozinha; a janela só lê.
- Anulação de voltas: incidente, boxes, ou mais de 1 s fora de pista; uma saída curta sem incidente não anula (já havia teste).
- Volta parcial ao ligar a meio da volta é descartada; voltas incompletas (reset, reboque) não são guardadas como limpas.
- Limites dos parâmetros do Corvette (barras 0-6, amortecedores 0-30 / 0-22, ABS e TC 0-11): a app nunca passa dos limites do manual (`table.target` devolve "limite").
- Sentido dos cliques nas sugestões normais (`advisor.py`): vem do manual do carro; confere com o Corvette.
- Relatórios de setup e de condução e o exemplo: geram-se sem erros (`setup-demo`, `demo`).
- Servidor da janela: só responde em 127.0.0.1 e com a chave no endereço (já havia teste).
- Análise estática (pyflakes): sem nomes indefinidos nem erros.

## Para ver mais tarde (não corrigido, não é erro claro)

- **Aviso de lados diferentes nas alturas e folgas** (`advisor.car_checks`): compara esquerda e direita também na altura ao solo e na folga do batente, que o jogo calcula sozinho e podem diferir umas décimas. Pode dar um aviso sem razão. Confirmar com um setup real antes de mudar.
- **Folha e painel calculados no fio da telemetria** (`live.atualiza_arranque`, a cada 20 s): demora pouco, mas durante esse tempo não se leem amostras. Não afeta tempos nem anulação; pode ir para outro fio se se notar.
- **Tempo da volta** é medido pelas amostras (erro até 1/60 s). O iRacing dá o tempo oficial (`LapLastLapTime`); vale a pena usá-lo numa próxima versão.
- **Regra do apoio pela velocidade máxima do próprio piloto** (`car_checks`): é circular (asa alta → velocidade baixa → "apoio médio"). Já registado; é tratado na revisão do método de setup.
- **Le Mans Ultimate** (`sources/lmu.py`) não foi revisto: o foco é o iRacing.
