# Driver DNA — protótipo (Fase 0)

Grava as tuas voltas no **iRacing** e diz-te, para o carro que estás a conduzir, **onde estás a perder tempo e porquê**, curva a curva. A referência és tu: a tua melhor passagem em cada curva e a tua volta teórica (soma dos teus melhores troços), sempre no mesmo carro e na mesma pista.

Os limiares das competências são provisórios e vão ser afinados com voltas reais.

## A app (a forma mais simples)

A app serve para uma coisa: chegar a um bom setup, com qualquer carro e pista.

**Um setup é um carro, uma pista e um tipo** (qualificação, corrida ou endurance). A app abre na lista dos teus setups: retomas um com um toque, ou começas outro e dizes para que é. O carro e a pista vêm do iRacing. Podes ter um setup de cada tipo no mesmo carro e pista, e as voltas e os testes de um nunca se misturam com os do outro. As voltas novas contam para o setup que abriste por último nesse carro e pista. As voltas gravadas antes de haver tipos ficam no primeiro tipo que escolheres.

A cor diz sempre o tipo: roxo é qualificação, verde é corrida, laranja é endurance. Cada setup tem cinco ecrãs:

| Ecrã | O que mostra |
| --- | --- |
| **O que mudar** | O que mudar já na garagem: onde está, de que valor para que valor, para que serve e porquê. As peças a mudar aparecem acesas no desenho do carro |
| **Folha de setup** | O setup inteiro, pela ordem e com os nomes da garagem do jogo. As linhas a mudar estão pintadas |
| **Afinar** | Escolhes o que sentes em pista e a app diz o que mudar por causa disso |
| **O carro** | Equilíbrio curva a curva, pneus, alturas reais e velocidade nas retas |
| **Testes** | O que cada setup fez ao teu tempo |

Nos gráficos do ecrã O carro, azul é a frente e rosa a traseira. O setup atualiza-se sozinho quando há voltas novas ou mudas o setup. Num carro ou numa pista novos a app mostra logo a folha e diz, em "O que a app ainda não sabe", o que lhe falta.

Duplo clique no atalho **Driver DNA** do ambiente de trabalho. Tudo está na mesma janela e a app **grava sozinha**: sempre que estás em pista, cada volta completa fica guardada, sem botão. Fechar a janela não pára a gravação, e o atalho volta a abri-la. O botão **Sair**, em cima à direita em todos os ecrãs, desliga a app por completo: acaba de guardar as voltas já feitas e deixa de gravar até a abrires outra vez. A volta a meio não fica guardada. A janela nunca se abre sozinha. Se tiveres o atalho de arranque em `shell:startup`, a app começa a gravar com o Windows, sem janela; apaga-o se não quiseres. Não é preciso calibrar nada: a app aprende os saltos sozinha quando mudas um parâmetro de cada vez. Os ficheiros `.bat` descritos abaixo continuam a funcionar, mas não são precisos. Não uses a app e o `gravar.bat` ao mesmo tempo: as voltas ficavam gravadas a dobrar. Se algo falhar, os pormenores ficam em `driver-dna.log`.

## 1. Instalar (uma vez)

1. Instala o Python 3.12 ou mais recente em [python.org/downloads](https://www.python.org/downloads/). No instalador, marca **"Add python.exe to PATH"**.
2. Descompacta esta pasta onde quiseres (por exemplo `Documentos\driver-dna`).
3. Faz duplo clique em **`instalar.bat`**. Instala o `numpy` e o `pyirsdk`, a biblioteca que lê o SDK oficial do iRacing.

No iRacing não é preciso configurar nada: o SDK de telemetria está sempre ligado enquanto o simulador está aberto.

## 2. Ver um exemplo sem conduzir

Duplo clique em **`demo.bat`**. Cria voltas de um piloto virtual em 3 carros do iRacing (Porsche 963 GTP, BMW M4 GT3 e Global Mazda MX-5 Cup) e abre o relatório. O piloto virtual tem hábitos e fraquezas programados (bloqueia rodas numa curva, patina noutra, fica sem pedais antes de acelerar…) e o relatório deve encontrá-los. O relatório de exemplo avisa no topo que os dados são simulados.

## 3. Gravar as tuas voltas

1. Duplo clique em **`gravar.bat`** (pode ficar aberto antes ou depois de abrires o iRacing).
2. Conduz normalmente (treino, qualificação ou corrida). Cada volta completa aparece na janela e fica guardada em `dados\`.
3. Fecha a janela ou carrega em Ctrl+C quando acabares.

A análise fica mais segura com cada volta limpa que fizeres com o mesmo carro na mesma pista. Não há um número mínimo a cumprir. Cada combinação carro + pista é analisada à parte. A primeira volta é descartada se começares a gravar a meio. Uma volta com saída de pista, incidente (x) ou passagem pelas boxes fica marcada como inválida.

## 4. Ver o relatório

Duplo clique em **`relatorio.bat`**. Abre `relatorio\driver-dna.html` no browser (funciona sem internet). Se tiveres gravado vários carros ou pistas, escolhes a sessão nos botões do topo; a mais recente aparece primeiro.

Também é criado `relatorio\dna.json` com todos os números.

## 5. Setup à tua condução (novo)

A app lê o setup do carro pelo SDK do iRacing, mede como o carro se comporta **com a tua condução** e diz-te **uma mudança de cada vez**, em cliques, com o valor antes e depois. O iRacing não deixa alterar o setup por fora: tu fazes o clique na garagem e a app confirma.

Há 11 GT3 com ficheiro tirado do manual oficial do iRacing (`driverdna/setup/cars`). Os outros carros funcionam com o que a app aprende na tua garagem: onde o sentido do clique não é conhecido, diz o efeito que procuras (por exemplo "mais macia") e não inventa um valor.

**Opcional: deduzir saltos das sessões antigas.** O `setup-historico.bat` lê os `.ibt` de `Documentos\iRacing\telemetry`. Só ajuda se tiveres usado setups diferentes: com 4 ou mais valores do mesmo parâmetro, o salto fica **provável** e confirma-se no jogo.

**Opcional, uma vez por carro: calibrar os saltos (5 minutos)**
1. Abre o iRacing numa sessão de treino com o carro e abre a Garagem.
2. Duplo clique em **`setup-calibrar.bat`**.
3. Em cada parâmetro clica **uma vez para a direita e uma vez para a esquerda**. Nas molas, duas ou três vezes para cada lado. A janela mostra o salto que aprendeu (por exemplo "Repartição de travagem: 54.0% -> 54.5%").
Sem isto a app sugere na mesma, mas nos parâmetros sem salto conhecido diz só "1 clique" e lê o valor depois. Nunca sugere um valor que o jogo não tenha.

**Em cada sessão**
1. Abre o `gravar.bat` e conduz com o mesmo setup. No fim, volta às boxes (assim a app lê as temperaturas e pressões dos pneus).
2. Duplo clique em **`setup.bat`**. Abre `relatorio\driver-dna-setup.html`, com os mesmos cinco ecrãs da app.
3. Faz a mudança, conduz outra vez e corre o `setup.bat` outra vez. O separador **Testes** diz se melhorou (tempo e comportamento) ou se deves voltar ao valor anterior.

Para ver um exemplo sem conduzir: **`setup-demo.bat`** (Corvette e piloto virtuais; o relatório avisa que os dados são simulados).

**Antes de saíres para a pista (novo)**: mal a app se liga ao iRacing e sabe o carro, a pista e o tempo, o ecrã **O que mudar** mostra o que mudar já no setup. Usa a referência mais recente de pilotos rápidos para esse carro e pista (`driverdna/setup/referencias.json`, atualizado pela pesquisa diária: tempo, velocidade de ponta, nível de apoio, pressões a quente e as condições em que foi feito), as condições de agora e os pneus do teu último stint. Exemplos: asa perto do máximo numa pista de pouco apoio, cambagem a mais pelas temperaturas dos pneus, pneus e ABS/TC de chuva. Também diz o tempo de referência corrigido para a temperatura da pista de agora (estimativa: 0,02 a 0,035 s por volta por cada °C a mais).

**Comparação com os outros carros**: numa sessão com outros carros da tua classe (treino aberto, qualificação, corrida), o gravador regista onde está cada carro e a app mede a velocidade de todos nas retas, sem contar passagens em aspiração. Se sais da curva igual e chegas ao fim da reta mais lento, é o setup (asa, rake ou caixa). Se já sais mais lento, é a saída da curva. Compara primeiro com carros iguais ao teu; se não houver pelo menos 2, com a classe (atenção: o BoP dá velocidades diferentes a carros diferentes).

**Condições**: cada volta guarda a temperatura do ar e da pista, a chuva e se a pista está molhada. Um teste antes/depois só conta se a pista estiver a ±6 °C e com o mesmo seco/molhado. Com chuva a app confere os pneus de chuva e o ABS e o TC pela gama de chuva do manual de cada carro; com pista quente avisa para as pressões e para mais apoio (manual p. 22).

**Como mede o comportamento**: compara o volante que dás com o que a curva pedia (distância entre eixos × curvatura real, tirada da rotação do carro). A desmultiplicação da direção é estimada a partir das tuas voltas. Perto do limite, volante a mais = a frente satura (subviragem); a menos ou contra-brecagem = a traseira sai (sobreviragem). Depois compara cada passagem com as tuas entradas (velocidade de entrada, travão a virar, rapidez no acelerador) para separar o que é do carro e o que é da condução.

**Sem número de voltas**: a app avalia cada volta e só propõe uma mudança quando o efeito se repete de volta para volta e é maior do que a tua variação normal (intervalo de 95%). Um defeito grande prova-se em poucas voltas; um pequeno demora mais, e até lá a app diz que ainda não sabe. As 2 primeiras voltas de cada saída são de aquecimento e não provam nada. Se houver mudanças na asa, nas alturas ou nas molas, as outras esperam pela medida nova.

**Para que é o setup**: escolhe no topo "Setup para" qualificação, corrida de 1 hora ou endurance. O iRacing só sugere. Com isso a app calcula o combustível pelo teu consumo e mostra à parte o que é só teoria. Nada disto muda a folha sozinho, e tempos feitos com cargas de combustível muito diferentes (mais de 8 L) não contam como teste de setup.

**Aderência em cada curva** (O carro › Equilíbrio): mostra quanta aderência usas a meio de cada curva, face ao máximo que já tiraste do carro com o mesmo setup. Conta com o apoio aerodinâmico e com a inclinação da pista (peso medido nos pneus, `VertAccel`). Se há margem e o carro está equilibrado, é condução. Se o carro sai de frente ou a traseira foge por causa dele, é setup. Com pista molhada, poucas curvas ou voltas gravadas antes desta versão, diz que não sabe. 100% não é o limite absoluto do pneu. Não muda as sugestões de setup.

**Limites atuais**: os limiares são provisórios até serem afinados com as tuas voltas reais; temperaturas dos pneus só depois de voltar às boxes; alturas ao solo em andamento só se o iRacing gravar esses canais no carro.

## 6. Voltas de outros pilotos (Garage 61)

A app usa por trás a volta de um piloto mais rápido, com o mesmo carro e pista, para acertar melhor no setup:
separa o erro de condução que se repete em todas as voltas do defeito do carro, e vê se te falta velocidade nas
retas ou nas curvas rápidas. Sozinha nunca muda a folha. Liga-se em **O carro › Garage 61**, no fundo do ecrã.

- **Automático:** na Garage 61, em *Developer portal › My applications*, pede uma aplicação com a permissão
  `driving_data` e cola a chave (token pessoal) na app. Ela diz logo se a chave deixa ver só a tua equipa ou também os outros pilotos. Ao entrares em pista, a app procura uma volta até 2% mais rápida
  do que a tua. Por norma a Garage 61 só deixa a app ver as tuas voltas e as dos teus colegas de equipa; para ver
  as outras voltas públicas é preciso a aprovação deles.
- **À mão:** exporta a volta em CSV na Garage 61 e escolhe o ficheiro na app.

O token fica só no teu PC (`dados/garage61/`), cifrado com a tua conta do Windows.

## O que é medido em cada curva

| Medição | Como (no iRacing) |
| --- | --- |
| Tempo perdido | Tempo no troço da curva face à tua passagem mais rápida |
| Ponto e distância de travagem | Onde começas e acabas de travar (LapDist) |
| Pressão máxima e ataque ao pedal | Pico do travão (BrakeRaw) e tempo até lá chegar |
| Desaceleração máxima | Em g (LongAccel) |
| Bloqueio de rodas | O carro desacelera menos do que é normal para esse pedal e essa velocidade |
| ABS | Quando o ABS está ativo (BrakeABSactive), em carros com ABS |
| Trail braking | Parte da travagem feita com o volante virado |
| Tempo sem pedais | Entre largar o travão e começar a acelerar |
| Velocidade de entrada, mínima e de saída | km/h |
| Mudança no ápex | Comparada com a tua melhor passagem |
| Acelerador | Quando começas a acelerar, quando chegas a fundo, levantamentos |
| Patinagem | O motor sobe de rotação mais do que o carro ganha velocidade |
| Controlo de tração | Acelerador aplicado (Throttle) abaixo do pedido (ThrottleRaw) |
| Escorregamento da traseira | Ângulo de deriva do carro acima de 5° (VelocityX/VelocityY) |
| Correções de volante | Inversões do volante a meio da curva |
| Passagens de caixa | Rotação na mudança face às luzes de mudança do carro |

As dicas têm em conta as ajudas que o carro tem (ABS, controlo de tração, equilíbrio de travagem), que o iRacing indica para cada carro.

## Limitações conhecidas

- Só Windows e só iRacing, por agora.
- O iRacing não dá em direto a velocidade de cada roda: bloqueios e patinagem são estimados (desaceleração e rotações do motor) e bloqueios muito curtos podem escapar.
- O iRacing não dá em direto a posição do carro: o mapa da pista é desenhado a partir da velocidade e do rumo, por isso pode não fechar perfeitamente.
- Temperaturas e desgaste dos pneus só são atualizados quando paras nas boxes, por isso não entram na análise volta a volta.
- Os setores são terços da volta, não os setores oficiais da pista.
- As recomendações comparam-te contigo próprio. Comparar com pilotos mais rápidos no mesmo carro fica para a fase seguinte.

## Para programadores

```
python -m driverdna gravar | analisar | demo   [--dados PASTA] [--saida PASTA] [--nao-abrir] [--sim iracing|lmu]
python -m pytest tests
```

- `driverdna/sources/iracing.py` — leitura do SDK do iRacing (pyirsdk)
- `driverdna/sources/lmu.py` — Le Mans Ultimate (guardado para mais tarde; `--sim lmu`)
- `driverdna/recorder.py` — junta frames em voltas
- `driverdna/analysis.py` — curvas, métricas por curva e por volta, volta teórica, recomendações, competências, hábitos
- `driverdna/report.py` — relatório de condução (HTML)
- `driverdna/app.py`, `driverdna/janela.html` — a janela da app
- `driverdna/setup/report.py` — os cinco ecrãs do setup
- `driverdna/ui/` — desenho do carro, estilo e letra Saira (licença OFL incluída)
- `driverdna/setup/cars/` — um ficheiro por carro, tirado do manual oficial
- `driverdna/demo.py` — piloto virtual para testes
