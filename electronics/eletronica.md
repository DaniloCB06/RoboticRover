# Eletrônica — RoboticRover

## 1. Controladores e comunicação

A Raspberry Pi 3 comunica-se com o computador remoto por Wi-Fi e com o Arduino Mega 2560 por USB serial. A webcam USB (480p, 30 FPS) e o botão de shutdown estão associados à Raspberry Pi. O Mega controla a tração e os servos convencionais e comunica-se com a ArbotiX-M por UART. A ArbotiX-M opera o barramento TTL half-duplex dos dois AX-12A.

![Diagrama de blocos](arquitetura-eletrica.png)

## 2. Distribuição de energia

A bateria alimenta a central de bateria, que distribui energia para dois ramos. O ramo de processamento alimenta a Raspberry Pi 3 com 5 V; o ramo dos atuadores passa pela chave geral S2. Assim, a alimentação dos atuadores pode ser interrompida sem interromper diretamente o ramo da Raspberry Pi. O botão de shutdown destina-se ao desligamento lógico da Raspberry Pi; não equivale a cortar a bateria.

| Ramo | Alimentação indicada no diagrama | Destino |
|---|---|---|
| Processamento | 5 V — XL6019 | Raspberry Pi 3 |
| Atuadores DYNAMIXEL | 12 V diretamente da bateria | ArbotiX-M e dois AX-12A |
| Servos convencionais | 5 V — LM2596 | MG996R e SG90 |
| Tração | 9 V — XL6019 | DRV8833 e dois LEGO NXT |

O Arduino Mega é alimentado pela porta USB da Raspberry Pi 3, que também estabelece a comunicação serial. A ArbotiX-M recebe 12 V diretamente da bateria pelo ramo da chave S2. A montagem deve compartilhar referência de GND entre dispositivos que trocam sinais, sem unir linhas de tensões diferentes.

A bateria e a central de bateria foram fornecidas pelo professor; seus modelos e a composição interna da central não foram identificados. Os conversores XL6019 foram confirmados na montagem. O INA226 e o HC-SR04 não foram implementados. A capacidade de corrente dos reguladores e a composição interna da central não estão documentadas.

## 3. Tração e manipulador

| Componente | Quantidade | Função |
|---|---:|---|
| LEGO NXT | 2 | Tração diferencial; encoders retornam sinais ao Mega |
| DRV8833 | Módulo(s) conforme montagem | Acionamento da tração por PWM |
| DYNAMIXEL AX-12A | 2 | Atuadores do manipulador, controlados pela ArbotiX-M |
| TowerPro MG996R | 1 | Servo convencional do manipulador |
| SG90 | 1 | Servo convencional do manipulador |

A L298N foi utilizada em experimentos anteriores e não integra a arquitetura final. Os sinais dos servos convencionais são fornecidos pelo Mega, enquanto a alimentação vem do ramo de 5 V dedicado.

## 4. Integração e segurança

Antes de energizar, conferir polaridade, continuidade, tensões de saída e GND comum. Testar os atuadores inicialmente sem carga e com as rodas suspensas. A chave S2 é o recurso físico de interrupção do ramo dos atuadores; não presumir que a parada por software substitui essa chave. A implementação de watchdog, limites de movimento e protocolo definitivo depende do firmware final.

Consultar a [documentação dos firmwares](firmware/firmware.md).


## 5. Conexões e pinagem de bancada

As tabelas registram a montagem experimental do Mega e os pinos do `sketch_TodosServos`. Não substituem a conferência física nem garantem a pinagem do firmware final.

### Arduino Mega 2560

| Dispositivo | Sinal | Pino |
|---|---|---|
| DRV8833 | IN1 / IN2 | D5 / D6 |
| DRV8833 | IN3 / IN4 | D11 / D10 |
| Encoder NXT 1 | A / B | D2 / D4 |
| Encoder NXT 2 | A / B | D3 / D7 |
| MG996R | Sinal | D12 |
| SG90 | Sinal | D8 |
| ArbotiX-M | Serial1 TX / RX | D18 / D19 |
| Raspberry Pi 3 | USB serial | USB |

### Alimentação e ligação dos módulos

- DRV8833: 9 V no ramo de potência, GND comum, OUT1/OUT2 para NXT 1 e OUT3/OUT4 para NXT 2. As anotações registram EEP em 5 V e ULT desconectado; conferir a identificação e a tensão lógica admissível no módulo físico.
- Encoders: alimentação lógica de 5 V registrada nas anotações de montagem; confirmar no barramento real antes de energizar. Nunca aplicar os 9 V dos motores aos encoders.
- MG996R e SG90: alimentação externa de 5 V conforme o diagrama, sinal nos pinos acima e GND comum.
- ArbotiX-M: alimentação pela entrada apropriada, 12 V diretamente da bateria, após S2 e jumper VIN conforme procedimento de bancada. Não aplicar 12 V ao FTDI.

### Conector da ArbotiX-M

| Pino | Marcação/cor anotada | Mega |
|---|---|---|
| 1 | GND preto | GND |
| 2 | CTS marrom | Não conectar |
| 3 | VCC vermelho | Não conectar |
| 4 | TXD laranja | TX1 D18 |
| 5 | RXD amarelo | RX1 D19 |
| 6 | RTS verde | Não conectar |

A nomenclatura TX–TX e RX–RX reproduz a montagem relatada, não uma regra universal de UART. Confirmar a direção elétrica efetiva (saída para entrada) antes de conectar. Não ligar o FTDI e o Mega simultaneamente à mesma UART.

Os dois AX-12A utilizam conectores DYNAMIXEL de três vias (GND, VDD, DATA). Os IDs 1 e 4 e as taxas de 115200 baud (USB) e 57600 baud (Serial1) pertencem aos ensaios registrados.

O diagrama não informa a pinagem GPIO do botão de shutdown. A documentação específica da Raspberry Pi permanece sob responsabilidade da área correspondente.

Consultar também [guia ArbotiX-M](firmware/testes/arbotix-board/arbotix_board.md) e [guia do Mega](firmware/testes/arduino-mega/arduino_mega.md).
