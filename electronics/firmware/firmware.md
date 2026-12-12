# Firmwares de eletrônica

Os códigos disponíveis são ensaios individuais, versões intermediárias de integração ou firmware de bancada. Nenhum é declarado firmware definitivo do rover.

| Código | Finalidade |
|---|---|
| [CodeArbotixTestV1.0](testes/arbotix-board/CodeArbotixTestV1.0/) | Comunicação e controle dos AX-12A |
| [CodeMegaTestV1.0](testes/arduino-mega/CodeMegaTestV1.0/) | Comunicação Mega–ArbotiX e tração histórica L298N |
| [controle_l298n_mega](testes/arduino-mega/controle_l298n_mega/) | Teste histórico da L298N |
| [skecth_nzt](testes/arduino-mega/skecth_nzt/) | DRV8833, NXT e encoders |
| [sketch_MG996R](testes/arduino-mega/sketch_MG996R/) | Servo MG996R |
| [sketch_SG90](testes/arduino-mega/sketch_SG90/) | Servo SG90 |
| [sketch_4Servos](testes/arduino-mega/sketch_4Servos/) | Integração intermediária de quatro atuadores |
| [sketch_TodosServos](testes/arduino-mega/sketch_TodosServos/) | Integração intermediária dos seis atuadores |
| [rover_manual](testes/arduino-mega/rover_manual/) | Bancada RR1 com watchdog e perfis DRV8833/L298N; não é o firmware final |

## Guias de programação

- [Arduino Mega 2560](testes/arduino-mega/arduino_mega.md)
- [ArbotiX-M — instalação da IDE, FTDI e comandos](testes/arbotix-board/arbotix_board.md)
- [Integração experimental dos seis atuadores](testes/arduino-mega/sketch_TodosServos/sketch_TodosServos.md)
- [Protocolo RR1 de bancada](../../docs/CONTROLE_MANUAL_MOTORES.md)

Cada sketch deve ser carregado individualmente na placa correspondente. Os protocolos dos ensaios não são intercambiáveis. O DRV8833 é o driver físico final; os perfis L298N permanecem apenas como histórico de testes.

## Firmware definitivo

A pasta [final/](final/) está reservada para os códigos que serão adicionados pela equipe, acompanhados da pinagem, protocolo, instruções de instalação e evidências de validação.
