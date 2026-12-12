# ArbotiX-M — Controle de Servomotores DYNAMIXEL

> **Estado:** documentação de ensaio ou versão intermediária. Não representa o firmware definitivo; a arquitetura física final utiliza Arduino Mega e DRV8833.


## Objetivo

Utilizar a ArbotiX-M como controladora dedicada aos servomotores DYNAMIXEL, recebendo comandos do Arduino Mega e retornando informações dos motores.

## Funcionamento

O firmware utiliza a biblioteca `ax12.h` para comunicação com os servomotores DYNAMIXEL por meio do protocolo 1.0.

A comunicação com o Arduino Mega é realizada pela interface serial externa, configurada em 57600 baud.

## Alimentação e conexões

### Alimentação e servomotores

Utilizar uma fonte externa regulada de **12 V CC**, com capacidade de corrente adequada aos dois AX-12A. A alimentação deve ser conectada à entrada de alimentação da ArbotiX-M, respeitando a polaridade indicada na placa. O jumper de seleção de alimentação deve estar na posição `VIN` durante a operação com os motores e durante o upload na configuração do projeto.

Os dois AX-12A devem ser conectados às portas DYNAMIXEL TTL de três vias da ArbotiX-M (GND, alimentação e dados), utilizando os cabos próprios dos servomotores. Os IDs utilizados são 1 e 4. Não aplicar 12 V ao conector FTDI ou aos pinos de comunicação do Arduino Mega.

## Configuração da Arduino IDE

### Instalação do suporte à ArbotiX-M

1. Instalar a [Arduino IDE](https://www.arduino.cc/en/software). A versão 1.8.19 é recomendada para compatibilidade com o pacote legado.
2. Acessar o repositório [bouraqadi/ArbotiX-M](https://github.com/bouraqadi/ArbotiX-M).
3. Selecionar `Code > Download ZIP` e extrair o arquivo.
4. Na Arduino IDE, acessar `Arquivo > Preferências` e identificar o local do Sketchbook. No computador utilizado no laboratório, o caminho era `C:\Users\aula2\Desktop\teste`.
5. Copiar as pastas `hardware` e `libraries` do repositório para o Sketchbook, preservando a estrutura interna. Evitar misturar versões antigas do pacote; fazer backup antes de substituir arquivos existentes.
6. Conferir a estrutura abaixo e reiniciar a IDE.
7. Em `Ferramentas > Placa`, selecionar `ArbotiX Std`. Caso necessário, verificar se o pacote Arduino AVR Boards está instalado no Gerenciador de Placas.

```text
Sketchbook/
├── hardware/
│   └── arbotix/
│       └── avr/
│           ├── boards.txt
│           ├── platform.txt
│           ├── programmers.txt
│           ├── bootloaders/
│           └── variants/
└── libraries/
    ├── ArbotiX/
    │   ├── ax12.h
    │   └── ax12.cpp
    └── Bioloid/
```

A biblioteca `ax12.h` fica na pasta `ArbotiX` na distribuição deste repositório. Não manter cópias incompatíveis da mesma biblioteca em outras pastas.

### Programação da ArbotiX-M via FTDI

Para realizar o upload na configuração utilizada no projeto, a ArbotiX-M deve estar **alimentada por uma fonte externa de 12 V CC, com o jumper em `VIN`, além de conectada ao computador pelo cabo USB–FTDI**. Não utilizar apenas o FTDI nessa configuração.

1. Com a alimentação desligada, desconectar o Mega e os servomotores para o teste inicial.
2. Conferir a orientação do cabo USB–FTDI de nível lógico de 5 V no conector FTDI da placa e a alimentação externa de 12 V na entrada apropriada.
3. Com acompanhamento do responsável pelo laboratório, energizar a placa e conferir o LED de alimentação.
4. Na IDE, selecionar `ArbotiX Std` e a porta COM correspondente ao FTDI em `Ferramentas > Porta`.
5. Abrir o firmware desejado. Para testar a programação, pode-se utilizar `Sketches/ArbotiXBlink/ArbotiXBlink.ino` do repositório.
6. Clicar em `Verificar` e depois em `Carregar`. No exemplo Blink, o LED `USER` deverá piscar.
7. Se a porta não aparecer, conferir o cabo e os [drivers FTDI](https://ftdichip.com/drivers/vcp-drivers/). Se ocorrer `not in sync`, verificar alimentação, jumper, porta, orientação do cabo e reset antes de considerar alterações no bootloader.
8. Após o upload, desligar a alimentação e desconectar o FTDI antes de conectar o Mega.

## Comunicação com o Arduino Mega 2560

Durante a operação, utilizar a interface externa Serial0/FTDI da ArbotiX-M e a `Serial1` do Mega, a **57600 baud**. Na montagem informada, as marcações dos conectores são **TX–TX e RX–RX**.

### Pinagem do conector FTDI

| Pino | Sinal | Conectar ao Mega |
|---|---|---|
| 1 | GND preto | GND |
| 2 | CTS marrom | Não conectar |
| 3 | VCC vermelho | Não conectar |
| 4 | TXD laranja | TX1 — pino 18 |
| 5 | RXD amarelo | RX1 — pino 19 |
| 6 | RTS verde | Não conectar |

A tabela registra a nomenclatura e as cores informadas para o conector utilizado no projeto; não representa uma regra universal de ligação UART. Eletricamente, uma saída TX deve comunicar-se com uma entrada RX. Conferir a direção efetiva dos sinais no conector antes de energizar, evitando ligar duas saídas entre si.

O Mega possui alimentação própria. A ArbotiX-M permanece alimentada pela fonte externa de 12 V, com jumper em `VIN`. Compartilhar apenas o GND e os sinais de comunicação, sem interligar as alimentações. Não conectar o FTDI USB e o Mega simultaneamente à mesma UART.

Referências: [Tutorial ArbotiX-M — NooTriX](https://nootrix.com/tutorials/arbotix-arduino-dynamixel-servos/#setUpArduinoIDE) e [repositório ArbotiX-M](https://github.com/bouraqadi/ArbotiX-M).

## Comandos implementados

| Comando | Função |
|---|---|
| `PING` | Testa a comunicação, retornando `PONG` |
| `GET <ID>` | Solicita os dados do servo informado |
| `SET <ID> <POS>` | Envia uma posição desejada ao servo |
| `ERR SERVO` | Indica falha ao consultar o servo |

O comando `GET` retorna:

`DATA ID POSICAO VELOCIDADE CARGA TENSAO TEMPERATURA`

Os valores são obtidos dos registradores dos servomotores, incluindo posição atual, velocidade, carga estimada, tensão e temperatura.

O comando `SET` confirma o envio da posição desejada, mas não garante que o motor tenha alcançado essa posição.

## Testes realizados

- Programação da ArbotiX-M pela Arduino IDE: OK.
- Comunicação direta com o PC via USB-FTDI: OK.
- Comunicação com o Arduino Mega: OK.
- Leitura de dados dos servos com IDs 1 e 4: OK.

Exemplos de respostas obtidas:

```text
DATA 1 282 0 0 120 26
DATA 4 562 0 0 120 27
```

Também ocorreram respostas `ERR SERVO`, indicando falhas em algumas consultas.

## Próximas etapas

- Verificar a estabilidade das leituras.
- Validar o controle de posição dos motores.
- Confirmar os limites dos servos utilizados.
- Implementar tratamento de falhas de comunicação.
