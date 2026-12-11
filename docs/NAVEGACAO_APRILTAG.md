# Busca e aproximação AprilTag

O iniciador carrega o seguidor na **estação base**, junto ao detector `tag25h9`.
A Pi transmite a câmera e valida os comandos antes de enviá-los ao Mega via RR2.
Nenhum detector é executado na Pi; o firmware atual do Mega/ArbotiX é reutilizado.

Ao clicar em **BUSCA**, o Rover primeiro posiciona o braço conforme a sequência
abaixo, mantendo as rodas desarmadas. Depois gira à esquerda enquanto recebe quadros novos
sem tags não visitadas. Ao ver uma candidata, para o giro e confirma em dois
quadros a tag mais próxima **entre as visíveis**. A Pi confirma **APROXIMACAO**,
trava o alvo e só então a estação envia referências de alinhamento e avanço.
Tags já visitadas são ignoradas. O alvo não muda quando outra tag passa a parecer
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
Uma falha leva ao manual quando há comunicação com a estação; nunca libera o
giro por timeout. Para tentar novamente, o operador solicita outra BUSCA.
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
- Quadros repetidos não renovam a tração. A observação deve ter até 350 ms desde
  a recepção do quadro na estação. Esse tempo não mede toda a latência da câmera.
- `drive` expira em 300 ms; a lease solicitada é no máximo 250 ms e é reduzida
  pela idade do quadro, incerteza de relógio e transporte. O watchdog do Mega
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
| `NAVIGATION_MAX_PWM` | `160` | Teto autônomo, de 1 a 255 |
| `NAVIGATION_MIN_PWM` | `160` | Referência de avanço perto do alvo |
| `NAVIGATION_TURN_PWM` | `65` | Giro de busca/alinhamento |

`MIN_PWM` e `TURN_PWM` devem ser positivos e não exceder `MAX_PWM`.
Os sliders são manuais; não aumentam os limites autônomos. `MOTOR_PWM` continua
limitando toda saída física, inclusive a navegação. O iniciador passa a mesma
configuração de navegação à Pi, independentemente de um `.env` antigo nela.

O detector reutiliza `.runtime/camera-calibration.json` ou
`STATION_CAMERA_CALIBRATION`, além de `STATION_TAG_SIZE_M`. Não é necessário
refazer as imagens de calibração se o arquivo e a montagem continuam válidos.
O protótipo `vision/seguidor_apriltag_pi3.py` não é iniciado por esse fluxo.

## Atualização na Pi

Antes do uso, atualizar
todo `apps/rover/roboticrover_pi3/` na Pi e reiniciar o iniciador/dashboard no Mac.
O iniciador verifica `STATION_NAVIGATION_SUPPORTED` e recusa uma Pi antiga.
Não é necessário regravar Mega ou ArbotiX para adicionar o seguidor.
Nenhum teste automatizado ou movimento físico foi executado nesta entrega.
