# Contrato MQTT v1 — preparação Pi 3

Tópicos usados pela dashboard, estação de visão e cliente da Pi. O backend serial
atua no Mega via RR2; o backend simulation valida o fluxo sem atuar em hardware.
Detalhes atuais: [Navegação AprilTag](../../docs/NAVEGACAO_APRILTAG.md).
O JSON Schema mantém as mensagens históricas do simulador com `simulated:true` e
adiciona `navigation_command` para a estação. O cliente operacional `roboticrover_pi3`
valida seus envelopes e prazos em `protocol.py`; seus ACKs/estados físicos não
usam o formato de saída legado do pacote `rover`.

| Tópico | Sentido | type | QoS | Retained |
|---|---|---|---|---|
| `station/heartbeat` | Node-RED → Pi | `heartbeat` | 1 | não |
| `rover/cmd/modo` | Node-RED → Pi | `mode_command` | 1 | não |
| `rover/cmd/manual` | Node-RED → Pi | `manual_command` | 1 | não |
| `rover/cmd/navigation` | Visão na estação → Pi | `navigation_command` | 0 para drive; 1 demais | não |
| `rover/status` | Pi → Node-RED | `status` | 1 | sim (LWT) |
| `rover/estado` | Pi → Node-RED | `state` | 1 | não |
| `rover/telemetria` | Pi → Node-RED | `telemetry` | 1 | não |
| `rover/alarme` | Pi → Node-RED | `alarm` | 1 | não |
| `rover/log` | Pi → Node-RED | `log` | 1 | não |
| `rover/cmd/ack` | Pi → Node-RED | `ack` | 1 | não |

Envelope de todas as mensagens:

```json
{
  "version":"1.0",
  "timestamp":"2026-11-10T17:30:00.000Z",
  "source":"raspberry-pi3",
  "simulated":false,
  "type":"status",
  "data":{"online":true,"hostname":"roboticrover"}
}
```

- `simulated:false` no status significa **disponibilidade efetiva do cliente Linux**; não significa que o Arduino ou os sensores estão conectados.
- `simulated:true` para ACK/estado indica validação **somente em software**, sem atuação física.
- `command_id` deve ser UUID, `expires_at` é ISO8601 com timezone e TTL ≤ 10 s; a estação emite 5 s para modos/PARAR e até 500 ms para direções, evitando reproduzir movimento atrasado.
- Mensagens maiores que 4096 bytes, com timestamps antigos/futuros, comandos duplicados ou retained são ignorados/rejeitados.
- `station/heartbeat`: `data.online=true` e `data.session_id` obrigatório. Espera em até 4 segundos de ausência de heartbeat.
- O `PARAR` em `rover/cmd/manual` ou `SEGURO_ESPERA` em `rover/cmd/modo` leva à espera segura de qualquer estado; no backend serial opt-in, também exige ACK do desarme do Mega.
- `state.data.manual_enabled` informa a autorização manual. Ela é concedida ao concluir aproximação (`AGUARDANDO_PEGA`) ou por `PARAR` com `take_control:true`, desde que o heartbeat seja válido. BUSCA, falhas e reconexão revogam a autorização; parada comum não cria autorização inicial.
- Comandos manuais aceitam `target:"rover"` (padrão) ou `target:"manipulator"`. O braço usa `SUBIR`/`DESCER`/`ESQUERDA`/`DIREITA`/`PARAR`; as rodas usam `AVANCAR`/`RECUAR`/`ESQUERDA`/`DIREITA`, as diagonais `AVANCAR_ESQUERDA`/`AVANCAR_DIREITA`/`RECUAR_ESQUERDA`/`RECUAR_DIREITA` e `PARAR`. As laterais giram no próprio eixo; as diagonais fazem curvas com metade da referência na roda interna. Diagonais dirigidas ao braço são rejeitadas. Estado e ACK identificam `control_target`. Por padrão não há atuação física; a ponte USB opt-in atua apenas na tração e rejeita movimentos do braço.
- No cliente Pi, `execution` distingue `simulated_only`, `not_dispatched`, `mega_accepted` e `failed`. `mega_accepted` é referência aceita pelo firmware, nunca confirmação de movimento medido. `motor_backend` no estado/status e `hardware_actuation` no estado identificam o backend habilitado. Roteiro: [CONTROLE_MANUAL_MOTORES.md](../../docs/CONTROLE_MANUAL_MOTORES.md).
- `manual_command.data.linear_speed_pct` e `angular_speed_pct` são inteiros opcionais de 0 a 100, com padrão 40. Estado e ACK informam os percentuais do destino selecionado. O Rover combina as componentes linear/angular na tração; para o braço os campos preparam a integração futura. A referência final zero solicita parada, e 100% respeita o limite `MOTOR_PWM` configurado na Pi.
- ACK documentado:

```json
{
  "version":"1.0",
  "timestamp":"2026-11-10T17:30:00.000Z",
  "source":"raspberry-pi3",
  "simulated":true,
  "type":"ack",
  "data":{
    "command_id":"0f5f52d4-68bb-41cb-ae5a-40b471a2438b",
    "accepted":true,
    "reason":"state_transition_simulated",
    "state":"BUSCA",
    "execution":"simulated_only"
  }
}
```

## Pendências de arquitetura

O firmware do Arduino Mega, ponte H, servos e sensores reais **não estão integrados**.
Este fluxo de teste jamais deverá ser usado como substituto de intertravamento físico,
watchdog no microcontrolador, validação de comandos no Arduino e parada de emergência.
Os estados desta versão são apenas uma demonstração de protocolo, não automação de navegação.

## Navegação AprilTag

`navigation_command` usa `target`, `drive`, `stop`, `arrived` e `reset_visits`.
A origem autorizada padrão é `station-navigation`. A Pi informa `search_id` como
`navigation_session`; cada comando do ciclo exige `sequence` crescente, exceto
`reset_visits`, permitido apenas em ESPERA. `drive` traz `phase`, `tag`,
`left_pwm`, `right_pwm`, `linear_pwm`, `angular_pwm`, `frame_id` e `observed_at`; só atua em BUSCA/APROXIMACAO
com heartbeat e imagem recentes, até o limite autônomo configurado na Pi.
`arrived` exige também `distance_m` e só libera manual após confirmação de parada.

A validade de drive/arrived é 500 ms, a lease máxima é 300 ms e a idade da
observação é limitada a 750 ms. Quadros não podem ser reutilizados para renovar
movimento. Fonte, retained, fase/ciclo, sequência, prazo e limites são verificados
em `protocol.py`/`rover_navigation.py`; o JSON Schema documenta a forma, não essas
condições temporais. A ponte da competição preserva QoS 0 de drive.
