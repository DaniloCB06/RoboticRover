# Firmware integrado do Mega — RR2

Este sketch agora usa RR2 para comunicação com a dashboard e a Raspberry Pi,
com rampa de PWM, watchdog, encoders e controle individual dos quatro servos.
As rodas aceitam PWM de -255 a +255; `CAPS` anuncia revisão de capacidades 3.
Regrave o Mega para usar 100% = PWM 255 com o cliente Python atualizado.
Os comandos de bancada M1/M2/S1/S2 não são aceitos por este firmware.

O arquivo `rover_integrated.h` deve permanecer na mesma pasta do `.ino`.
Placa: Mega 2560; biblioteca Servo 1.3.0; DRV8833; Serial USB 115200;
Serial1 com a ArbotiX a 57600. Não há centralização automática no boot.

Veja o [guia completo de ligação, comandos, limites e operação](../../../docs/CONTROLE_INTEGRADO_RR2.md).
Os sketches individuais anteriores continuam disponíveis nas outras pastas.
