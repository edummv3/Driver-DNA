# Revisão do PR 4 (amortecedores, asa do manual, Garage 61) — 22/12/2026

Feita sobre o ramo do PR 4 (`claude/project-thread-0kq6h3`, commit `4af3ac4`), que contém o PR 3
e este contém a revisão de baixo. O separador "Outro piloto" já saiu no PR 4 e não foi mexido; as
correções que só existem no PC (barra traseira repetida, Temerario, biblioteca) também não.

Testes: 180 passam (173 de antes + 7 novos). Os testes das correções 13 e 14 falham sem elas.

| # | Gravidade | Ficheiro | O que acontecia | Correção |
|---|-----------|----------|-----------------|----------|
| 13 | Média | `referencia.py` | Uma volta de referência de outro traçado da mesma pista (ex.: variante mais curta) passava: o CSV só traz a posição na volta de 0 a 1 e a app esticava-o ao comprimento da pista do piloto. Só a forma das velocidades a podia apanhar, e duas variantes parecidas enganam-na. Podia então passar a culpa de um sintoma para a condução. | Compara a distância percorrida (quando o ficheiro traz o tempo) e o tempo da volta (do nome do ficheiro ou da Garage 61) com os do piloto: mais de 5% de diferença, a referência não é usada e o diagnóstico fica igual. |
| 14 | Média | `setup/advisor.py`, `setup/engine.py` | O ecrã Amortecedores podia dizer "estão bem" (medido nas voltas) e o Afinar sugerir mexer na compressão rápida (pela teoria), ou ao contrário do que a medida pede. | Com os amortecedores medidos, o Afinar só sugere a mudança que a medida pede. Por medir, fica como estava. |

Verificado e sem erro: sem referência o diagnóstico não muda; referência feita no vácuo (mais rápida
só nas retas) não passa a culpa para o piloto (teste novo); sem internet a Garage 61 diz para ver a
ligação, não volta a perguntar durante 30 min e não prende a telemetria (corre noutro fio); sem
token não faz pedidos; o token não aparece nas mensagens, nos registos nem nos relatórios, só sai
cifrado pela conta do Windows (`dados/garage61/token.bin`, inútil noutro PC); a folha refaz-se a
cada 20 s em menos de 1 ms; carros sem ficheiro do manual e telemetria sem os canais dos
amortecedores dão "por medir"/"sentido por confirmar" em vez de erro; asa do manual não tira asa com
a traseira solta nem volta a uma asa já testada e pior.

Só no PC se confirma: a cifra do token (só existe no Windows), a ligação real à Garage 61 (nomes
dos canais no CSV deles e se trazem o tempo), os canais dos amortecedores nos .ibt reais do
Corvette e de outro carro, e a primeira leitura de todos os .ibt depois da atualização (a versão
das alturas mudou, por isso relê-os uma vez; pode demorar uns minutos).

---

# Revisão de erros e ligações — 22/12/2026

Feita sobre o ramo do PR 2 (`claude/project-thread-cq2r1f`, commit `63c6533`), que já tem as
correções de 20/12 (secção de baixo). O PC tem correções posteriores que não estão no GitHub
(pedido repetido da barra traseira, teste no Temerario, biblioteca de setups): **não foram tocadas**.
Os commits são pequenos e um por assunto, para a junção no PC ser simples.

Testes: 120 passam (117 de antes + 3 novos). Cada teste novo falha sem a correção.

Verificado e sem erro: importações (pyflakes), comandos do `__main__` e ficheiros `.bat`, dados
que o gravador escreve e que a análise lê (campos de cada volta), rotas da janela (`estado`,
`r/setup`, `r/exemplo`, `r/novo`, letra, ícone), troca de ecrãs na janela (testado num browser),
os 11 ficheiros de carros (o sentido das barras, amortecedores, ABS e TC de cada um chega aos
textos e às sugestões). Num teste com cada um dos 10 outros carros sem voltas, em 3 pistas, não
aparece nenhum valor do Corvette (159 kPa, 9,5°, 1,5 mm, 5 mm, páginas do manual).

| # | Gravidade | Ficheiro | O que acontecia | Correção |
|---|-----------|----------|-----------------|----------|
| 8 | Média | `setup/alturas.py` | Enquanto conduzes, o jogo escreve o .ibt da saída em curso e a hora dele muda sem parar. A app usava essa hora para saber se havia alturas novas: a cada 20 s voltava a ler e analisar todas as voltas gravadas e abria o .ibt em curso inteiro (pode ter centenas de MB), a disputar o computador com o simulador. | A hora do ficheiro em curso não conta até o jogo parar de escrever; o cabeçalho diz se está aberto e, se estiver, a telemetria não é lida. |
| 9 | Média | `live.py` | A conta da asa e das alturas (que compara as retas com os outros carros) corria no fio da telemetria a cada 20 s, mesmo sem nada mudar. O ecrã de um carro ou pista sem voltas não a recebia, ao contrário da folha. | Fica guardada até mudarem as voltas, os .ibt ou o setup; o ecrã sem voltas recebe a mesma conta. |
| 10 | Baixa | `janela.html`, `ui/relatorio.js` | O ecrã "Folha de setup" chama-se `#folha`. Um endereço com o nome da versão anterior (`#setup`, `#pista`, `#conducao`) caía no ecrã "Agora" (foi o que se viu no teste sem janela). No relatório aberto fora da app, mudar o `#` do endereço não mudava de ecrã. | Os nomes antigos levam ao ecrã certo (`#setup` → Folha) e o relatório segue o `#`. |
| 11 | Baixa | `sources/iracing.py` | Se o aprendiz do setup falhasse com um erro de tipo, era chamado uma segunda vez (um `except TypeError` antigo, de quando só tinha 2 argumentos), escondendo o erro. | Os dois que recebem aceitam os 3 argumentos: chamada única. |
| 12 | Baixa | vários | Código que já ninguém usava: `_gain` (relatório de condução), `GAIN`, `_axle_txt` e importações soltas (`advisor`), `resumo_curto` (`arranque`), `MECANICOS` (`setup_completo`). | Retirado. `REMEDIES` e `garage_location` ficam porque os testes os usam. |

Para ver mais tarde (não é erro claro): o painel ao vivo guarda o texto "para que serve" sem o
corrigir para o sentido de cada carro, mas esse texto não aparece em lado nenhum (os ecrãs usam o
do relatório, que está certo). `setup_lido` é escrito e só os testes o leem.

---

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
