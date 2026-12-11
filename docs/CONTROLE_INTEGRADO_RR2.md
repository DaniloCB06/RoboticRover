# Dashboard → Raspberry Pi → Mega: rodas e servos

O controle integrado usa o firmware
[`sketch_TodosServos`](../firmware/arduino-mega/sketch_TodosServos/sketch_TodosServos.ino)
com protocolo **RR2**, USB a **115200 baud, 8N1** e CRC-16. O firmware antigo
`rover_manual` continua disponível como RR1, somente para tração.

## Potência, velocidade e ângulo

Nas rodas, PWM é a referência aplicada à ponte H. Não é um ângulo, velocidade
medida ou potência elétrica em watts. Os sliders do Rover usam a escala completa
de 8 bits: **0% = PWM 0**, **40% = PWM 102**, **50% = PWM 128** e
**100% = PWM 255**. O arredondamento é feito para o inteiro mais próximo,
com meio ponto afastado de zero. O slider linear controla avanço/ré; o angular
controla os giros. A interface mostra percentual e PWM selecionado em tempo real,
além dos alvos E/D e do PWM retornado pelo firmware.

O limite de saída padrão é `MOTOR_PWM=255`. Um `--motor-pwm` menor limita
explicitamente a saída sem reescalar os sliders; a dashboard informa esse limite.
Por exemplo, selecionar 100% com `--motor-pwm 80` solicita a escala 255, mas a
saída fica limitada a 80. Remova o parâmetro antigo ou use `--motor-pwm 255`
para aproveitar a faixa completa.

O PWM das rodas é **direto, sem rampa de aceleração**. Os dois valores são
recebidos no mesmo quadro `WHEELS` e aplicados na mesma atualização do Mega.
Em avanço/ré, selecionar PWM 90 solicita magnitude 90 nos dois lados de uma vez;
nas curvas as magnitudes podem diferir. Isso sincroniza a atualização das
referências, não a velocidade física das rodas, que continua sem PID.

Uma inversão em movimento zera os dois motores e aguarda 50 ms antes de aplicar
o novo par. O firmware também mantém essa pausa para inversões recebidas
diretamente. STOP, desconexão e expiração zeram a tração e cancelam pares pendentes.
Os servos continuam usando sua própria velocidade angular configurável.

Os sentidos foram corrigidos na saída comum da Pi para a montagem atual:
frente/ré e esquerda/direita passam a corresponder aos botões, às setas e ao
WASD. A montagem usa polaridade elétrica padrão negativa nos dois lados para
avançar. `--invert-left` e `--invert-right` permitem inverter uma roda em relação
a esse padrão, caso a montagem física seja alterada.

Os encoders retornam **contagens relativas**. Não foi implementado movimento
de exatamente 30°, distância em centímetros ou velocidade em RPM: isso exige
calibrar contagens por volta, transmissão e rodas. Não há PID de velocidade.

Nos servos, o alvo é informado em **graus**. O slider angular controla a
velocidade de mudança da referência: 40% de 90°/s corresponde a 36°/s.
Isso não garante que a posição física acompanhe essa velocidade sob carga.

## Operação na dashboard

1. Entre em **MANUAL** e escolha **Pilotar Rover** ou **Controlar braço**.
2. No Rover, segure um direcional para renovar o movimento; solte para parar.
   Um clique curto produz somente um pulso curto, sem deslocamento fixo.
3. No braço, selecione S1/Punho (MG996R), S2/Garra (SG90), S3/Ombro
   (AX-12A ID 1) ou S4/Base (AX-12A ID 4).
4. Punho/Garra não têm retorno de posição. Na primeira utilização, informe um
   ângulo inicial correspondente à montagem e clique **Aplicar ângulo inicial**.
   Nas próximas execuções, a referência salva fica disponível para os comandos
   ±5° e **Segurar até o alvo**. O primeiro comando manual recupera a referência
   no Mega e pode mover o servo. A dashboard identifica essa posição como estimada;
   **Aplicar outro ângulo inicial** permite corrigir a referência antes da recuperação.
   Iniciar a aplicação ou reconectar a rede não recupera fisicamente os servos.
5. S3/S4 inicializam a referência pela posição recebida da ArbotiX. Sem leitura
   recente, os movimentos são bloqueados. Consultar posição não envia movimento.
6. Use **−5°/+5°** para solicitar um passo com validade curta. Para um alvo maior,
   informe o ângulo e mantenha **Segurar até o alvo** pressionado. Soltar congela
   a referência. Um passo pode parar antes de completar se sua validade expirar,
   especialmente com velocidade baixa; a interface mostra a referência retornada.
7. **■ Parar** congela as referências do braço e desarma a tração. Os servos
   mantêm sustentação/torque; não é um comando de desenergização.

As teclas/setas no modo braço aumentam ou diminuem o ângulo da junta
selecionada. Não representam movimento cartesiano da garra. Os percentuais
do Rover e do braço permanecem independentes. Os limites exibidos são os
configurados para cada junta, inicialmente os nominais 0–180° e 0–300°.

A interface separa **alvo**, **referência comandada** e **posição medida**.
MG996R/SG90 mostram posição medida indisponível. AX-12A mostram o retorno real
do registrador de posição. Um ACK confirma aceitação pelo Mega, não chegada
ao alvo. A tração mostra PWM aplicado pelo firmware e contagens dos encoders.

### Referências salvas de Punho e Garra

A Pi salva as últimas referências de S1/S2 retornadas pelo Mega em
`.runtime/servo-references.json`, na raiz do projeto. Não salva um alvo ainda
não alcançado pela rampa. As referências são atualizadas em memória com a
telemetria e gravadas, quando mudam, no máximo uma vez por segundo durante
o movimento. Ao parar um comando do braço, a Pi consulta a referência final
e grava imediatamente. O arquivo usa substituição atômica e sincronização
no disco; não faz parte do Git e não requer escrita na EEPROM do Arduino.

O histórico é associado ao identificador USB estável do Mega. Arquivos
inválidos, referências fora dos limites e histórico de outra placa não são
aplicados. Sem identificador USB estável, a recuperação fica indisponível.
Problemas de leitura/gravação aparecem na dashboard e no log, sem liberar
movimentos nem bloquear o enlace serial por uma falha de armazenamento.

Uma referência salva é uma estimativa da posição física: movimentar o braço
desligado invalida essa suposição, e uma interrupção de energia pode perder as
últimas atualizações. Ombro/Base continuam usando o retorno da ArbotiX.
Esta funcionalidade exige atualizar a estação e os módulos Python da Pi;
não exige regravar Mega ou ArbotiX.

## Ligação preparada

| Interface | Ligação |
| --- | --- |
| Pi → Mega | Cabo USB de dados; selecionar a porta por `/dev/serial/by-id/` |
| DRV8833 / NXT 1 | Entradas D5 e D6 |
| DRV8833 / NXT 2 | Entradas D11 e D10; lógica reversa preservada do código recebido |
| Encoder NXT 1 | A=D2, B=D4 |
| Encoder NXT 2 | A=D3, B=D7 |
| MG996R / S1 | Sinal D12 |
| SG90 / S2 | Sinal D8 |
| Mega → ArbotiX-M | TX1/D18 → RX da ArbotiX; RX1/D19 ← TX; GND comum |
| AX-12A | IDs 1 e 4, firmware da ArbotiX em `CodeArbotixTestV1.0` |

O RR2 integrado destina-se ao **Mega 2560 e DRV8833**. L298N permanece no
firmware RR1 separado. As fontes dos atuadores devem ser próprias e adequadas,
com GND comum dos sinais; não alimente motores pelo 5 V da Pi/Mega. A tensão
de alimentação dos encoders ainda depende da conferência da montagem.

## Preparação do firmware e da Pi

Grave no Mega a pasta `firmware/arduino-mega/sketch_TodosServos/`, incluindo
`rover_integrated.h`, com a biblioteca oficial **Servo 1.3.0**. A ArbotiX mantém
seu firmware próprio de `PING`, `GET` e `SET`; não usa RR2 diretamente.

A Pi precisa do pacote `pyserial` e do usuário no grupo `dialout`. A preparação
usa as permissões existentes, sem liberar escrita pública na porta USB.
`--serial-port auto` prefere um único identificador contendo Arduino/Mega;
na ausência desse nome, exige uma única porta estável disponível. Se houver
mais de uma candidata, informe o caminho explicitamente. Não seleciona uma
porta arbitrária quando há ambiguidade.

Sem Arduino conectado, selecione explicitamente simulação:

```bash
.venv/bin/python inicia_comunicacao.py --motor-backend simulation
```

Depois de gravar o firmware, conectar a USB e conferir a montagem, basta iniciar
a estação base. O padrão é serial, integrado RR2, porta automática, PWM máximo
255 e escolha automática entre comunicação local e professor:

```bash
.venv/bin/python inicia_comunicacao.py
```

Não é necessário alterar `inicia_comunicacao.py` para informar a porta real:
use `--serial-port /dev/serial/by-id/IDENTIFICADOR_REAL` quando ela existir.
Para desativar a atuação física, use `--motor-backend simulation`.
O handshake de versão rejeita firmware RR1/legado em modo integrado.

**Para PWM completo, regrave o Mega** com `sketch_TodosServos.ino` e
`rover_integrated.h` da mesma pasta. O protocolo continua RR2; a resposta `CAPS`
agora anuncia revisão de capacidades **4**, com limite 255 e PWM direto. As
revisões anteriores são recusadas pelo cliente atualizado antes de armar os
motores, com instrução de regravação. A ArbotiX não precisa ser regravada.

Configurações adicionais no `.env` da estação, transmitidas à Pi pelo iniciador:

| Configuração | Padrão | Significado |
| --- | --- | --- |
| `MOTOR_PWM` | `255` | Limite explícito da saída, 1..255; o iniciador usa `--motor-pwm` |
| `SERVO_MAX_DEG_PER_SEC` | `90` | Limite da velocidade da referência, 1..90°/s |
| `SERVO_LIMITS_DEG` | `[[0,180],[0,180],[0,300],[0,300]]` | Limites por S1..S4, a reduzir após calibração mecânica |
| `MOTOR_LEASE_MS` | `300` | Validade local; o iniciador usa 300 ms |
| `MOTOR_RAMP_PWM_PER_SEC` | `0` | Parâmetro legado, sem efeito; o controle das rodas é direto |

## Mensagens e watchdog

A dashboard envia pelo WebSocket/HTTP da estação; Node-RED publica comandos
MQTT de curta validade. A Pi valida fase manual, origem, UUID, alvo, limites e
expiração antes de enviar serial. Trocar entre rodas e braço solicita parada.
Os novos comandos internos são:

```json
{"kind":"manual","target":"manipulator","action":"SERVO","servo_id":3,"angle_deg":150,"angular_speed_pct":40,"duration_ms":300}
```

`SERVO_REF` usa o mesmo formato para aplicar a referência inicial de S1/S2.
Os envelopes MQTT recebem `command_id`, `timestamp` e `expires_at` na estação.
No modo competição, permanecem nos tópicos privados da própria equipe.

O quadro USB é `RR2|sessão|sequência|operação|a|b|ttl|CRC\n`.
`HELLO`, `CAPS`, `ARM`, `WHEELS`, `DISARM`, `SERVO`, `SINIT`, `SRATE`
e `STATE` têm ACK correlacionado. `ENC`, `PWM`, `ANGLE` e `AXPOS` retornam
telemetria. Números de encoder usam 32 bits; ângulos usam décimos de grau.

O Mega recebe somente o último alvo, sem fila de movimentos. Expirar a validade
de até 500 ms zera rodas e congela referências do braço, independentemente da
Pi ou da rede. Consultas de telemetria e configuração da velocidade dos servos não renovam
movimentos. O cliente usa 300 ms e a dashboard renova enquanto o operador segura.
CRC inválido, frame excessivo ou comando rejeitado desarmam a atuação.

### Relógios da estação e da Pi

O iniciador sincroniza uma referência de tempo por SSH antes de iniciar os
processos remotos e novamente a cada reconexão. A Pi ancora o horário da estação
em `CLOCK_MONOTONIC_RAW`, sem alterar o relógio do sistema e sem depender de
internet/NTP. Assim, diferenças entre os relógios não expiram artificialmente
os comandos. A incerteza medida é descontada do prazo de forma conservadora;
uma incerteza acima de 100 ms impede a inicialização dessa sessão.

O terminal mostra `Tempo Mac–Pi sincronizado...`; o status expõe a origem da
referência e a incerteza. Mensagens realmente expiradas continuam rejeitadas e
agora recebem ACK negativo `command_expired_before_rover`, em vez de ficar sem
resposta. A validade dos movimentos e o watchdog do Mega não foram ampliados.

Se o watchdog já desarmou a referência anterior, uma nova referência ainda
válida pode fazer um único rearme, consumindo o tempo restante do próprio
comando. Um comando vencido não é renovado e não bloqueia permanentemente uma
serial saudável; falhas reais de serial continuam gerando `MOTOR_SERIAL_FAULT`.

## Verificação desta entrega

Firmware compilado para Mega 2560 com Arduino AVR Boards 1.8.6 e Servo 1.3.0.
A compilação original não realizou upload nem acionou atuadores. Em
10/12/2026, o operador confirmou a operação manual dos motores das rodas e
dos servos do braço pela dashboard, com Mega e ArbotiX conectados à Pi.
Não foram criados nem executados testes automatizados.

Em 10/12/2026, o firmware de PWM 0–255 foi gravado no Mega pela USB da Pi,
usando avrdude 8.0-arduino.1 sem instalação de pacotes do sistema. A ferramenta
verificou os 19.140 bytes gravados, e a consulta do protocolo confirmou RR2,
capacidades revisão 3 e tração desarmada. Foram enviados apenas comandos de
identificação, desarme e consulta de capacidades; nenhum comando de movimento.
O firmware anterior foi salvo em `.runtime/backups/mega-pwm255-*/before.hex`
na Pi, com uma cópia e relatórios em `.runtime/mega-pi-upload/` na estação.

A correção anterior de sincronização e rearme foi instalada na Pi, com os seis
arquivos conferidos por SHA-256, sem exigir nova gravação das placas.
A alteração posterior da escala PWM
0–255 exige a nova gravação do Mega descrita acima. A estação deve usar o iniciador
atualizado; uma instalação nova da Pi precisa também dos módulos atualizados
de `apps/rover/roboticrover_pi3` e do contrato de mensagens.


## Recuperação de falhas sem reiniciar o manual

A Pi distingue a recusa de uma junta (`CommandRejected`) da perda da serial.
O NACK/4 de SERVO/SINIT informa referência/retorno indisponível e mantém o
USB aberto. O comando é rejeitado, sem travar o manual nem as outras juntas.
A serial perdida é fechada e substituída por uma sessão nova em segundo plano,
com HELLO/DISARM/CAPS/STATE e nenhuma repetição de ARM, rodas ou servo.
As tentativas têm intervalo de 3 segundos após cada conclusão.

O modo manual permanece selecionável durante essa recuperação, com a estação
conectada. Selecionar o modo não confirma execução física: movimentos só são
enviados após o Mega voltar e receber uma nova ação válida do operador.
A interface cancela teclas/botões mantidos ao mudar a conexão USB; CRC,
expiração, heartbeat e watchdog continuam ativos. Não é necessário alterar o
firmware do Mega ou da ArbotiX para essa recuperação no cliente da Pi.
