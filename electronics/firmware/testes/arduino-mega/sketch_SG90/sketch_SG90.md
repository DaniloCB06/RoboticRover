# SG90 — Controle de Posição

> **Estado:** documentação de ensaio ou versão intermediária. Não representa o firmware definitivo; a arquitetura física final utiliza Arduino Mega e DRV8833.


## Objetivo

Controlar um servomotor SG90 pelo ATmega328P (Arduino Uno/Nano), usando comandos enviados pelo Monitor Serial.

## Funcionamento

O código utiliza a biblioteca `Servo.h` para solicitar ângulos de 0° a 180°. O valor comandado não é uma medição do ângulo real. Comunicação serial: **115200 baud**, com final de linha **Nova linha**.

## Conexões

| Fio / terminal | Conexão | Função |
|---|---|---|
| SG90 — laranja | Arduino **D8** | Sinal de controle |
| SG90 — vermelho | Fonte externa **5 V** | Alimentação do servo |
| SG90 — marrom | GND da fonte e GND do Arduino | Terra comum |

**Atenção:** não alimente o servo diretamente por um pino digital. Utilize uma fonte regulada adequada e compartilhe o GND com o ATmega.

## Comandos implementados

| Comando | Função |
|---|---|
| `S2 90` | Solicita 90° ao SG90 |
| `S2 <ANG>` | Solicita ângulo entre 0° e 180° |
| `STATUS` | Exibe o último ângulo solicitado |
| `CENTER` | Solicita a posição de 90° |

## Teste

Com o eixo livre e a alimentação conferida, envie `S2 90`, `S2 110`, `S2 70` e `STATUS`. Comece com movimentos pequenos para evitar batidas nos limites mecânicos.
