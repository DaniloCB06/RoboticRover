# Arduino — Firmwares de Controle e Comunicação

**Atualização do controle integrado:** `sketch_TodosServos` agora utiliza RR2,
PWM direto nas rodas e watchdog. Os comandos M1/M2/S1/S2 descritos abaixo registram a
interface de bancada anterior. Para o sketch atual e a comunicação com a Pi,
consulte [Controle integrado RR2](../../docs/CONTROLE_INTEGRADO_RR2.md).


## Objetivo

Reunir os códigos de teste e integração dos atuadores do robô. O firmware integrado atual utiliza o **Arduino Mega 2560** como controlador central de seis motores: dois LEGO NXT, um MG996R, um SG90 e dois DYNAMIXEL AX-12A, estes últimos controlados por meio da ArbotiX-M.

Os sketches independentes permanecem disponíveis para testes de subsistemas. Não devem ser carregados simultaneamente no mesmo microcontrolador.

## Estrutura da pasta

| Diretório | Arquivo principal | Finalidade |
|---|---|---|
| [`CodeMegaTestV1.0/`](CodeMegaTestV1.0/) | `CodeMegaTestV1.0.ino` | Versão anterior: comunicação com ArbotiX-M e tração por L298N |
| [`controle_l298n_mega/`](controle_l298n_mega/) | `controle_l298n_mega.ino` | Teste independente da L298N com watchdog de 350 ms |
| [`skecth_nzt/`](skecth_nzt/) | `skecth_nzt.ino` | Controle de dois LEGO NXT por DRV8833 e leitura dos encoders |
| [`sketch_MG996R/`](sketch_MG996R/) | `sketch_MG996R.ino` | Controle individual do MG996R |
| [`sketch_SG90/`](sketch_SG90/) | `sketch_SG90.ino` | Controle individual do SG90 |
| [`sketch_4Servos/`](sketch_4Servos/) | `sketch_4Servos.ino` | Controle integrado anterior dos dois NXT, MG996R e SG90 |
| [`sketch_TodosServos/`](sketch_TodosServos/) | `sketch_TodosServos.ino` | Firmware integrado atual: dois NXT, MG996R, SG90 e dois AX-12A |

Os exemplos anteriores de NXT e servos convencionais foram desenvolvidos com a pinagem do ATmega328P (Uno/Nano). O firmware integrado atual é destinado ao Mega 2560, mantendo essa pinagem e acrescentando a interface Serial1.

## Arquitetura do sistema

```text
PC / Raspberry Pi 3
        │ USB Serial — 115200 baud
        ▼
Arduino Mega 2560
        ├── DRV8833 ── NXT 1 (M1)
        │           └─ NXT 2 (M2)
        ├── Encoders dos dois NXT
        ├── MG996R (S1)
        ├── SG90 (S2)
        └── Serial1 — 57600 baud
                  ▼
              ArbotiX-M
                  ├── AX-12A ID 1 (S3)
                  └── AX-12A ID 4 (S4)
```

A L298N não faz parte do firmware integrado atual. Seus sketches são testes separados e apresentam conflitos de pinagem com o controle dos NXT e servos.

## Conexões elétricas — firmware integrado atual

### DRV8833 e motores LEGO NXT

| Ponte H | Arduino / conexão |
|---|---|
| IN 1 | D5 |
| IN 2 | D6 |
| IN 3 | D11 |
| IN 4 | D10 |
| OUT 1 | NXT 1 — terminal 1 |
| OUT 2 | NXT 1 — terminal 2 |
| OUT 3 | NXT 2 — terminal 1 |
| OUT 4 | NXT 2 — terminal 2 |
| EEP | 5V |
| GND | GND comum |
| VCC | Positivo da fonte de 9 V |

O negativo da fonte de 9 V deve estar ligado ao GND comum. Os nomes dos terminais seguem a identificação informada para o módulo.

### Barramento dos encoders NXT

A ordem das linhas corresponde à ordem dos fios no barramento customizado.

| Barramento NXT | Arduino Mega / conexão |
|---|---|
| 1º Preto — GND | GND |
| 1º Vermelho — VCC | Alimentação lógica dos encoders |
| 2º Preto — Encoder 1 Canal 1 | D2 |
| 3º Preto — Encoder 1 Canal 2 | D4 |
| 4º Preto — Encoder 2 Canal 1 | D3 |
| 5º Preto — Encoder 2 Canal 2 | D7 |

A tensão de VCC dos encoders ainda precisa ser confirmada. Não utilize a alimentação de 9 V dos motores nesse barramento.

### MG996R — S1

| MG996R | Arduino Mega / conexão |
|---|---|
| Sinal | D12 |
| VCC | Fonte externa de 5–6 V |
| GND | GND comum |

### SG90 — S2

| SG90 | Arduino Mega / conexão |
|---|---|
| Sinal | D8 |
| VCC | Fonte externa de 5 V |
| GND | GND comum |

### ArbotiX-M

| ArbotiX-M | Arduino Mega |
|---|---|
| TX | D18 (TX1) |
| RX | D19 (RX1) |
| GND | GND |

A comunicação utiliza UART TTL a **57600 baud**. A tabela segue as marcações do conector da ArbotiX-M informadas para a montagem: TX com TX e RX com RX. Essas marcações não implicam unir duas saídas elétricas; confirme a direção efetiva dos sinais no conector antes de energizar. Não conecte o VCC do Mega à ArbotiX-M.

### Alimentação da ArbotiX-M

| ArbotiX-M | Fonte de 12 V CC |
|---|---|
| Entrada positiva | Positivo |
| GND | Negativo |

Confira o jumper na posição VIN e a polaridade antes de energizar.

### AX-12A — S3 (ID 1)

| ArbotiX-M | AX-12A ID 1 |
|---|---|
| GND | GND |
| VDD | VDD |
| DATA | DATA |

### AX-12A — S4 (ID 4)

| Barramento DYNAMIXEL | AX-12A ID 4 |
|---|---|
| GND | GND |
| VDD | VDD |
| DATA | DATA |

Utilize os conectores DYNAMIXEL de três vias apropriados. Os dois servos compartilham o barramento TTL e podem ser conectados em cadeia. A fonte deve ser dimensionada para a corrente dos atuadores.

### Cuidados com alimentação

- Utilize alimentação externa adequada aos motores e servos, sem depender da corrente fornecida pelo USB do Mega.
- Compartilhe o GND entre os circuitos que trocam sinais.
- Não interligue diretamente os positivos das fontes de 5 V, 9 V e 12 V.
- Realize as conexões com a alimentação desligada e confira a pinagem com o responsável pelo laboratório antes dos testes.

## Programação e comunicação serial

### Arduino Mega 2560

O firmware integrado `sketch_TodosServos/sketch_TodosServos.ino` deve ser carregado pela conexão USB do Mega, selecionando **Arduino Mega or Mega 2560** na Arduino IDE e a porta COM correspondente.

### ArbotiX-M

O firmware da ArbotiX-M deve ser carregado separadamente, utilizando o cabo USB-FTDI conectado à interface de programação da controladora. Selecione a placa ArbotiX correspondente na Arduino IDE e a porta COM do FTDI. Confira a alimentação e a configuração do jumper da placa antes do upload.

Desconecte os sinais seriais do Mega durante a programação via FTDI. Para operação normal com o Mega, desconecte o FTDI e utilize apenas TX, RX e GND conforme a tabela anterior. A biblioteca `ax12.h` é utilizada na ArbotiX-M, não no Mega.

| Interface | Taxa | Função |
|---|---|---|
| `Serial` do Mega | 115200 baud | Comunicação USB com PC ou Raspberry Pi |
| `Serial1` do Mega | 57600 baud | Comunicação com ArbotiX-M |

Os comandos são enviados em ASCII, terminados por nova linha (`\n`).

## Comandos do firmware integrado

| Comando | Atuador / função | Intervalo ou comportamento |
|---|---|---|
| `M1 <PWM>` | NXT 1 | -255 a 255 |
| `M2 <PWM>` | NXT 2 | -255 a 255 |
| `S1 <ANG>` | MG996R | 0° a 180° |
| `S2 <ANG>` | SG90 | 0° a 180° |
| `S3 <ANG>` | AX-12A ID 1 | 0° a 300° (intervalo nominal) |
| `S4 <ANG>` | AX-12A ID 4 | 0° a 300° (intervalo nominal) |
| `S3` | AX-12A ID 1 | Consulta individual dos dados reais |
| `S4` | AX-12A ID 4 | Consulta individual dos dados reais |
| `PING` | ArbotiX-M | Teste de comunicação; resposta esperada `PONG` |
| `GET <ID>` | DYNAMIXEL | Consulta direta pelo ID real |
| `SET <ID> <POS>` | DYNAMIXEL | Posição bruta de 0 a 1023 |
| `STATUS` | Sistema | Exibe os estados locais e solicita os dados reais dos AX-12A |
| `CENTER` | Quatro servomotores | S1/S2 em 90°; S3/S4 em 150° nominal |
| `STOP` | Dois NXT | Zera o PWM dos NXT |
| `ZERO` | Encoders | Zera as contagens relativas |

Os limites da tabela são os aceitos pelo software, não necessariamente os limites seguros da montagem mecânica. O firmware converte o ângulo dos AX-12A para a posição bruta por arredondamento de `angulo × 1023 / 300`. Os comandos `SET` originais continuam disponíveis e atualizam a última posição solicitada dos IDs 1 e 4.

## Monitoramento e retorno de dados

O comando `STATUS` apresenta:

- M1 e M2: PWM solicitado e contagem relativa dos encoders.
- S1 e S2: último ângulo solicitado; não há medição do ângulo real.
- S3 e S4: último ângulo solicitado e, após a resposta da ArbotiX-M, posição medida, velocidade bruta, carga estimada bruta, tensão e temperatura.

A resposta original da ArbotiX-M é preservada no formato:

```text
DATA ID POSICAO VELOCIDADE CARGA TENSAO TEMPERATURA
```

O Mega também imprime uma interpretação identificando S3 ou S4 e convertendo a posição em graus e a tensão em volts. O retorno dos AX-12A ocorre de forma assíncrona, após o bloco inicial de `STATUS`. Uma resposta `ERR SERVO` indica falha de consulta; ainda não há timeout específico para ausência de resposta.

## Comportamento na inicialização e limitações

- Os NXT iniciam com PWM zero.
- MG996R e SG90 recebem posição inicial de 90°.
- O Mega não envia comandos de movimento aos AX-12A na inicialização; a última posição solicitada é inicialmente desconhecida.
- Os encoders fornecem contagens relativas, sem controle PID.
- O controle reverso do NXT 2 mantém a lógica de PWM invertido no D11 do código original.
- O watchdog de 350 ms pertence aos sketches antigos da L298N e não está presente no firmware integrado atual. Os NXT podem manter o último PWM após perda de comunicação.
- `STOP` não desabilita os servos nem substitui uma parada de emergência física.
- A versão integrada atual ainda requer validação de compilação, comunicação e funcionamento individual em bancada supervisionada.

## Pinagem da L298N — somente sketches independentes antigos

Esta tabela não se aplica ao firmware integrado de seis motores.

| L298N | Arduino Mega |
|---|---|
| ENA | D8 |
| IN1 | D4 |
| IN2 | D5 |
| ENB | D9 |
| IN3 | D6 |
| IN4 | D7 |

Os comandos antigos de tração no formato `pwmEsq,pwmDir` e o watchdog de 350 ms permanecem documentados para esses sketches, mas não estão disponíveis no firmware integrado atual.

## Documentação detalhada

- [Arduino Mega ↔ ArbotiX-M](CodeMegaTestV1.0/ArduinoToArbotix.md)
- [LEGO NXT e DRV8833](skecth_nzt/LEGO_NXT.md)
- [MG996R](sketch_MG996R/MG996R.md)
- [SG90](sketch_SG90/SG90.md)
- [Controle integrado anterior dos quatro motores](sketch_4Servos/Controle_Integrado.md)
- [ArbotiX-M](../arbotix-board/arbotix.md)

## Uso

1. Selecione o sketch e a placa correspondentes na Arduino IDE.
2. Confira as conexões, as fontes e o GND comum com a alimentação desligada.
3. Para o firmware integrado, programe separadamente o Mega por USB e a ArbotiX-M por FTDI.
4. Abra o Monitor Serial do Mega em 115200 baud, com final de linha **Nova linha**.
5. Valide inicialmente a comunicação com `PING` e as leituras com `STATUS`, `GET 1` e `GET 4`, antes de testar movimentos em bancada supervisionada e sem carga mecânica.
