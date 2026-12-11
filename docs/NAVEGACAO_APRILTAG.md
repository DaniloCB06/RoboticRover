# Busca e aproximação AprilTag

O iniciador carrega o seguidor na **estação base**, junto ao detector `tag25h9`.
A Pi transmite a câmera e valida os comandos antes de enviá-los ao Mega via RR2.
Nenhum detector é executado na Pi; o firmware atual do Mega/ArbotiX é reutilizado.

Ao clicar em **BUSCA**, o Rover primeiro posiciona o braço conforme a sequência
abaixo, mantendo as rodas desarmadas. Depois gira à esquerda enquanto recebe quadros novos
sem tags não visitadas. Ao ver uma candidata, para o giro e confirma em dois
quadros a tag mais próxima **entre as visíveis**. A Pi confirma **APROXIMACAO**,
trava o alvo e só então a estação envia referências de alinhamento e avanço.
Tags já visitadas e a **AprilTag 0** são ignoradas na navegação autônoma.
A tag 0 pode continuar aparecendo na visualização, mas nunca é escolhida como
alvo; se somente ela estiver visível, a busca continua girando.
A Pi também rejeita comandos autônomos que indiquem essa tag.
O alvo não muda quando outra tag passa a parecer
mais próxima durante a aproximação.

A câmera usa X positivo para a direita: uma tag à direita pede mais PWM na roda
esquerda. Fora de aproximadamente 12,6° de alinhamento, o Rover gira no próprio
eixo; dentro desse intervalo, avança e corrige a direção por diferença de PWM.
Não há PID de velocidade das rodas nem rampa de aceleração. O avanço usa PWM
160 e o giro usa PWM 65 por padrão; nas correções em curva, a roda interna
pode receber menos PWM. Isso não equivale a medir velocidade em m/s.

## Preparação do braço antes de cada busca

A Pi executa sequencialmente, com as rodas desarmadas:

| Ordem | Junta | Referência alvo |
| --- | --- | --- |
| 1 | S1 — Punho | 132,6° |
| 2 | S3 — Ombro | 233,7° |
| 3 | S4 — Base | 239,3° |

A garra S2 não faz parte dessa sequência. O deslocamento usa o limite angular
existente com percentual de 40% e renovações de até 300 ms, sem bloquear MQTT.
Ombro/Base exigem retorno recente da ArbotiX dentro de 1° do alvo. Punho confirma
somente a referência comandada dentro de 0,15°; não há sensor de posição física
para S1. São exigidas duas atualizações de retorno/referência e 300 ms de
estabilidade por junta. O firmware atual arredonda a saída convencional para
graus inteiros: a referência de 132,6° corresponde aproximadamente a 133° no
sinal de S1. A resolução efetiva depende também do servo/montagem.

Sem referência de Punho, a Pi recupera a salva. Se nunca houve referência salva,
o comando BUSCA define explicitamente 132,6° como referência inicial, podendo
movimentar S1 diretamente. Os limites configurados das três juntas são conferidos
antes de iniciar a sequência. Não há movimentação de braço no boot/reconexão.

Enquanto `search_pose_status=positioning`, a estação mostra a junta em preparação
e não envia comandos de giro, alvo ou parada de navegação: uma parada cancelaria
a lease do próprio servo. A Pi bloqueia também `drive`/`target` até `ready`.
O detector AprilTag pode continuar processando a imagem nessa fase, sem atuar
nas rodas. Ao concluir Base, a estação volta a confirmar tags em quadros recentes.

Cada junta tem até 20 segundos para confirmar posição. Falta de retorno, erro
serial, MANUAL/PARAR/ESPERA ou perda de heartbeat interrompem a preparação.
Uma falha leva a ESPERA com o manual disponível quando há comunicação com a
estação; nunca confirma chegada nem libera o giro por timeout. Para tentar novamente, o operador solicita outra BUSCA.
A preparação reutiliza RR2; não exige regravar Mega ou ArbotiX.

## Distância e confirmação de chegada

O padrão de parada é **18 cm estimados**: **10 cm desejados + 8 cm de margem**
para o erro relatado. `NAVIGATION_UNCERTAINTY_M=.05` muda esse valor para 15 cm.
A distância usa a norma da pose 3D, do centro óptico da câmera ao centro da tag.
Não inclui deslocamento câmera/para-choque nem distância de frenagem medida.
A margem não constitui garantia de erro máximo da câmera.

Ao atingir esse limite, a estação envia parada e exige pelo menos três quadros
distintos, mantendo a condição por 300 ms. A Pi exige pelo menos 200 ms sem
referência de movimento, confirma o desarme, grava `.runtime/visited-tags.json`
e libera **CAPTURA_MANUAL**, com o manipulador selecionado. A identificação da
peça passa a executar automaticamente; o detector AprilTag deixa de executar.
A publicação da peça mantém o funcionamento anterior.

MANUAL/Espaço permite interromper antes da chegada, sem registrar uma visita.
ESPERA cancela a operação. Ocultar caixas na dashboard não interrompe o seguidor.

## Interrupções e prazos

- Sem detecção nova, vídeo recente ou heartbeat, não se renova o movimento.
- Se perder o alvo, para e aguarda a **mesma** tag reaparecer; não segue outra tag.
- Quadros repetidos não renovam a tração. A observação deve ter até 750 ms desde
  a recepção do quadro na estação. Esse tempo não mede toda a latência da câmera.
- `drive` tem envelope de 500 ms; a lease solicitada é no máximo 300 ms e é reduzida
  pela idade do quadro, incerteza de relógio, transporte e pelos 300 ms desde a
  emissão do comando. Um envelope ainda válido não permite executar uma
  referência de movimento antiga. O watchdog do Mega
  continua ativo. Comandos atrasados, retained, de outro ciclo/fase ou repetidos
  por sequência/quadro são rejeitados na Pi.
- Reconectar o cliente da Pi leva a ESPERA, sem repetir movimentos anteriores.
  Se reiniciar somente a visão durante uma busca, use ESPERA e BUSCA para iniciar
  um novo ciclo; sequências antigas não autorizam uma retomada silenciosa.

O seguidor não detecta obstáculos fora da AprilTag e não usa ainda o HC-SR04.
Os PWM e a distância real de parada precisam ser conferidos no Rover montado.

## Configuração na estação

| Variável | Padrão | Efeito |
| --- | --- | --- |
| `NAVIGATION_CLEARANCE_M` | `0.10` | Distância desejada, em metros |
| `NAVIGATION_UNCERTAINTY_M` | `0.08` | Margem somada à distância desejada |
| `NAVIGATION_MAX_PWM` | `160` | PWM linear inicial, antes de haver seleção salva |
| `NAVIGATION_MIN_PWM` | `160` | Configuração legada; o slider define a referência efetiva |
| `NAVIGATION_TURN_PWM` | `65` | PWM angular inicial, antes de haver seleção salva |

Durante BUSCA/APROXIMACAO, o cartão **Velocidade · Rover automático** usa os
sliders para `linear_pwm` e `angular_pwm` de 0 a 255. O percentual é mostrado ao
lado do PWM; 100% corresponde a 255. Linear afeta o avanço, Angular afeta o giro
de busca e o alinhamento. Zero pausa essa componente. Os valores são aplicados
nos próximos quadros recentes; nenhuma atualização usa de novo um quadro antigo.

Os valores ficam em `.runtime/navigation-controls.json` na estação. Ao sair do
automático, o cartão volta aos percentuais próprios do Rover manual ou do braço;
eles não são sobrescritos. `MOTOR_PWM` continua limitando a saída física. Os
limites `NAVIGATION_MAX_PWM`/`TURN_PWM` são padrões iniciais, não tetos que
reduzem silenciosamente o valor selecionado pelo operador.

A interface consulta/ajusta essas referências por `POST /api/rover/vision` com
`{"action":"navigation","linear_pwm":160,"angular_pwm":65}`. Os comandos
`drive` transportam os dois valores selecionados, além do par de rodas derivado.
A Pi valida ambos e confirma **cada** referência de movimento. A estação mantém
no máximo um `drive` aguardando ACK e limita novos envios a 10 Hz. Enquanto
aguarda, conserva somente o quadro mais recente para a próxima decisão; não
acumula comandos. Sem ACK em 600 ms, a referência anterior já venceu e a próxima
tentativa usa uma imagem nova. Um quadro já enviado nunca é reutilizado.

Ao confirmar uma candidata, a estação pede parada e aguarda a Pi travar esse
mesmo alvo. Repetições de `target`/`arrived` são limitadas a uma a cada 500 ms;
paradas sem novo movimento são limitadas a uma por segundo. Uma parada após
movimento continua imediata. Isso evita que STOP/TARGET por quadro formem uma
fila na frente dos comandos de avanço.

O detector nativo decodifica apenas ID/cantos. A pose é calculada por
`solvePnP`/`IPPE_SQUARE` do OpenCV, com alternativa iterativa e rejeição de poses
inválidas ou erro de reprojeção acima de 5 pixels. A ordem dos cantos preserva
a convenção AprilTag. O alinhamento usa a posição do centro da tag na imagem,
reduzindo dependência de uma orientação 3D ambígua. Isso substitui a rotina que
emitiu 408 mensagens `more than one new minima found` no ensaio observado.
A estimativa ainda depende do tamanho real da tag e da calibração da câmera.
Referência: https://docs.opencv.org/4.x/d5/d1f/calib3d_solvePnP.html

Falhas durante o automático interrompem em ESPERA com `navigation_error`, sem
marcar a tag como visitada. O manual continua selecionável. Só uma chegada
validada define `arrival_confirmed=true`, registra `arrival_distance_m` e entra
automaticamente em CAPTURA_MANUAL. Uma falha quando já estava no manual preserva
o modo manual. O quadro de estado distingue interrupção, atraso e chegada.

O detector trabalha fora da trava usada pelo MQTT; uma inferência em andamento
pode terminar após a mudança de fase, mas seu resultado é descartado e nenhuma
nova inferência começa fora de BUSCA/APROXIMACAO. Os logs do ensaio anterior
registraram `motor_serial_fault` e `observação de navegação vencida`; esses
registros não identificam por si só uma causa elétrica. Uma leitura visual de
1,1 m não satisfaz a condição de chegada de 18 cm. Os ACKs e logs novos
distinguem falha de serial, referência vencida e chegada após a instalação.

O detector reutiliza `.runtime/camera-calibration.json` ou
`STATION_CAMERA_CALIBRATION`, além de `STATION_TAG_SIZE_M`. Não é necessário
refazer as imagens de calibração se o arquivo e a montagem continuam válidos.
O protótipo `vision/seguidor_apriltag_pi3.py` não é iniciado por esse fluxo.

## Atualização na Pi

Antes do uso, atualizar
todo `apps/rover/roboticrover_pi3/` na Pi e reiniciar o iniciador/dashboard no Mac.
O iniciador exige `NAVIGATION_CONTROLS_REVISION >= 3` para garantir o ACK de
cada referência e recusa uma Pi antiga.
Não é necessário regravar Mega ou ArbotiX para adicionar o seguidor.
Nenhum teste automatizado ou movimento físico foi executado nesta entrega.
