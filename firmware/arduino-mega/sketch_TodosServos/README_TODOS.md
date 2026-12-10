# Firmware integrado do Mega — RR2

Este sketch agora usa RR2 para comunicação com a dashboard e a Raspberry Pi,
com PWM direto, watchdog, encoders e controle individual dos quatro servos.
As rodas aceitam PWM de -255 a +255; `CAPS` anuncia revisão de capacidades 4.
Os dois valores de rodas mudam na mesma atualização, sem rampa de aceleração.
Inversões em movimento mantêm uma pausa de 50 ms com os dois motores zerados.
Regrave o Mega e atualize a Pi para usar esse controle com sentidos corrigidos.
Os comandos de bancada M1/M2/S1/S2 não são aceitos por este firmware.

O arquivo `rover_integrated.h` deve permanecer na mesma pasta do `.ino`.
Placa: Mega 2560; biblioteca Servo 1.3.0; DRV8833; Serial USB 115200;
Serial1 com a ArbotiX a 57600. Não há centralização automática no boot.

Veja o [guia completo de ligação, comandos, limites e operação](../../../docs/CONTROLE_INTEGRADO_RR2.md).
Os sketches individuais anteriores continuam disponíveis nas outras pastas.
