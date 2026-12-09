# RoboticRover — Equipe `rover04`

Monorepo de software, comunicação MQTT, visão computacional, dashboard do operador e firmware do projeto **RoboticRover** (Competição Rover — *Mars 2020 / Perseverance*).

> **Aviso de segurança e estado atual:** o cliente padrão da Raspberry Pi 3 e o simulador rodam em modo **simulação** (`MOTOR_BACKEND=simulation`) e **não acionam hardware físico** sem habilitação explícita. A tração manual via USB serial (`RR1`) e o firmware de bancada (`rover_manual`) estão preparados e validados contra Mega virtual; o controle integrado de rodas e servos está preparado no firmware RR2, com rampas e watchdog, e aguarda validação física. **Parada via MQTT não substitui uma chave física de emergência.**

---

## Sumário

1. [Objetivos do Projeto](#1-objetivos-do-projeto)
2. [Regras da Competição e Interface Oficial (`rover04`)](#2-regras-da-competição-e-interface-oficial-rover04)
3. [Arquitetura do Sistema](#3-arquitetura-do-sistema)
4. [O que Já Foi Feito](#4-o-que-já-foi-feito)
5. [O que Deve Ser Feito (Pendências e Próximos Passos)](#5-o-que-deve-ser-feito-pendências-e-próximos-passos)
6. [Inicialização Rápida com `inicia_comunicacao.py` (Mac + Raspberry Pi 3)](#6-inicialização-rápida-com-inicia_comunicacaopy-mac--raspberry-pi-3)
7. [Instalação e Execução por Sistema Operacional (Com e Sem Docker)](#7-instalação-e-execução-por-sistema-operacional-com-e-sem-docker)
8. [Como Operar, Visualizar e Testar](#8-como-operar-visualizar-e-testar)
9. [Configuração (`.env`), Tópicos MQTT e Contratos](#9-configuração-env-tópicos-mqtt-e-contratos)
10. [Estrutura do Repositório e Documentação](#10-estrutura-do-repositório-e-documentação)

---

## 1. Objetivos do Projeto

Construir e operar um rover terrestre teleoperado e semi-autônomo composto por **Raspberry Pi 3**, **Arduino Mega 2560**, **ArbotiX-M** (ou driver de servos), **webcam USB** e **estação-base (Ground Station)**, capaz de:

1. **Explorar a arena e aproximar-se de forma autônoma** dos artefatos espalhados no grid, orientando-se por marcadores **AprilTag** e visão computacional.
2. **Identificar artefatos via YOLO** na estação-base (evitando sobrecarga da Raspberry Pi 3) e publicar a detecção oficial no broker da competição.
3. **Permitir captura manual segura** do artefato pelo operador através da **Dashboard do Operador**, com separação explícita entre pilotagem do chassi e controle do manipulador, usando apenas o vídeo POV do robô e a câmera da arena.
4. **Transportar e descarregar o artefato** na área de descarga (com busca de bônus para navegação autônoma até a descarga).
5. **Cumprir integralmente o contrato oficial da competição** ([Contrato_de_interface_das_equipes.md](Contrato_de_interface_das_equipes.md)): telemetria MQTT isolada em `rover/rover04/#`, transmissão de vídeo H.264 via WebRTC/WHIP, watchdog/homem-morto ≤ 0,5 s e transparência total do modo (`MANUAL` vs `AUTONOMO`).

---

## 2. Regras da Competição e Interface Oficial (`rover04`)

Resumo das regras oficiais descritas em [Contrato_de_interface_das_equipes.md](Contrato_de_interface_das_equipes.md):

- **Arena e Artefatos:** 8 artefatos distribuídos num grid (`hiperboloide`, `argola_pequena`, `argola_grande`, `cilindro`, `exotico`, podendo incluir `dados` conforme atualização do contrato). As **AprilTags** servem apenas para orientação e não valem pontos diretos.
- **Pontuação por Artefato (marcada pelo juiz):**
  - **Detectou:** identificação correta do artefato via YOLO (`rover/rover04/detection`).
  - **Descarregou:** artefato entregue na área de descarga.
  - **Autônomo (bônus):** `Detectou` + `Descarregou` com a navegação em modo autônomo (a descarga em si pode ser manual).
- **Autonomia Obrigatória:** a aproximação ao artefato (`BUSCA_ARTEFATO`) e a navegação até o alvo ou área de descarga (`NAVEGACAO`) exigem modo **`AUTONOMO`**. Pilotar manualmente nessas fases gera alerta automático ao juiz e **penalidade de tempo**.
- **Artefato Derrubado:** artefato derrubado no transporte ou por colisão é removido da rodada e perde os pontos já marcados.
- **Troca de Ferramenta:** permitida manualmente por um membro da equipe, com o robô parado/em espera, com o relógio correndo.
- **Visão do Operador:** o operador só pode visualizar o **POV do próprio robô** e a **câmera oficial da arena** (`http://<IP_SERVIDOR>:8080/arena.html`).
- **Segurança Obrigatória (Homem-Morto):** o robô deve interromper os motores em **≤ 0,5 s** se parar de receber `cmd/vel` ou se perder conexão com o broker MQTT.
- **Padrão Obrigatório de Vídeo:** H.264 *Constrained Baseline*, sem B-frames, 1 fatia por quadro, keyframe a cada 1 s com SPS/PPS repetidos, `640×480` até 30 fps, bitrate ≤ 1500 kbps, retransmitido pela estação-base via **WebRTC/WHIP** (`http://<IP_SERVIDOR>:8889/rover/rover04/whip`) sem recodificação.
- **Proibições:** publicar fora de `rover/rover04/#`; publicar vídeo fora de `rover/rover04` ou acima de 1500 kbps; enviar `detection` em massa para "chutar" classes (vale a primeira válida); declarar `AUTONOMO` enquanto pilota manualmente.

### Checklist de Homologação com o Juiz (Seção 6 do Contrato)

1. Conexão MQTT com `rover04`, `rover/rover04/status` = `online` e Last Will `offline` ao desconectar.
2. `state`, `mode` e `battery` chegando e atualizando corretamente no painel.
3. Vídeo POV do robô no painel via relay da estação-base, sem listras e com latência < 0,5 s.
4. Operador visualizando o POV local (independente do servidor) e a câmera oficial da arena.
5. Mensagens `detection` no console do juiz e transições `ARTEFATO_ENCONTRADO` e `COLETA`.
6. Alerta de autonomia disparado se o robô declarar `MANUAL` durante `NAVEGACAO`.
7. Comandos da estação chegando ao robô com confirmação em `rover/rover04/mode`.
8. Teste de homem-morto: desligar a estação com o robô em movimento → parada em ≤ 0,5 s.

---

## 3. Arquitetura do Sistema

```text
┌─────────────────────────── ROVER (Hardware Embarcado) ───────────────────────────┐
│                                                                                  │
│  Webcam USB ──► Raspberry Pi 3 (camera.py + competition_video.py / aiortc)       │
│                    │                                                             │
│                    ├── Vídeo H.264 via WebRTC/WHIP ──────────────────────────┐   │
│                    ├── FSM, Watchdog e Cliente MQTT (roboticrover_pi3) ◄──┐  │   │
│                    │                                                      │  │   │
│                    └── USB Serial 115200 (Protocolo RR2 + CRC-16)         │  │   │
│                          ▼                                                │  │   │
│                   Arduino Mega 2560 (Watchdog local + Ponte H)            │  │   │
│                     ├── Ponte H (DRV8833 / L298N) ──► Motores LEGO NXT    │  │   │
│                     └── Serial1 (57600) ──► ArbotiX-M ──► Servos AX-12A   │  │   │
└───────────────────────────────────────────────────────────────────────────┼──┼───┘
                                                                            │  │
                         Wi-Fi / Rede Local (MQTT v5 + WebRTC)              │  │
                                                                            ▼  ▼
┌──────────────────────── ESTAÇÃO-BASE (Notebook / Mac / PC) ──────────────────────┐
│  • Mosquitto local (:1883)       • Node-RED (:1880) + Dashboard (/dashboard)     │
│  • MediaMTX (:8890 WHIP/WHEP)    • Visão YOLO na estação (station_vision :8891)  │
│  • Ponte MQTT competição (competition_station.py) + Forwarding WHIP              │
└───────────────────────────────────────┬──────────────────────────────────────────┘
                                        │ Modo 2 (Competição: MQTT + WHIP)
                                        ▼
                       Servidor Oficial da Arena (rover04)
                 Broker :1883 │ WebRTC :8889 │ Painel/Arena :8080
```

O sistema opera em **dois modos principais**:
- **Modo 1 (Local / Laboratório):** sem dependência do servidor do professor. O Mosquitto, Node-RED, MediaMTX e YOLO rodam localmente; a Pi conecta ao broker local via túnel SSH reverso (`18883 → 1883`) e envia vídeo WHIP para a estação.
- **Modo 2 (Competição `rover04`):** a Pi e a ponte da estação conectam ao broker oficial do professor (`COMPETITION_HOST:1883`), a estação retransmite o vídeo H.264 da Pi via WHIP para o servidor sem recodificar, exibe a câmera da arena na Dashboard e publica `rover/rover04/detection`.

---

## 4. O que Já Foi Feito

Resumo consolidado do que já está implementado no repositório (detalhes e histórico de auditoria em [ROADMAP_CODIGO_ROBOTICROVER_2026-11-16.md](ROADMAP_CODIGO_ROBOTICROVER_2026-11-16.md)):

### Comunicação, Protocolos e Infraestrutura
- **Broker Mosquitto + Node-RED** configurados tanto para **Docker Compose** ([compose.yaml](compose.yaml)) quanto para **execução nativa sem Docker** (Windows, macOS e Linux).
- **Contratos JSON v1 versionados** ([shared/contracts/v1/messages.schema.json](shared/contracts/v1/messages.schema.json) e [shared/contracts/MQTT_V1.md](shared/contracts/MQTT_V1.md)) com validação de UUID v4, TTL (`expires_at`), rejeição de comandos `retained`, deduplicação, Last Will (`rover/status`) e watchdog de heartbeat (`station/heartbeat`, timeout de 4 s).
- **Simulador Python completo** (`apps/rover/rover/`): máquina de estados, injeção de falhas (`--fault-after`, `--crash-after`), telemetria simulada de bateria/temperatura e separação entre tração e manipulador.
- **Cliente da Raspberry Pi 3 validado em placa real** (`apps/rover/roboticrover_pi3/`): testado em Raspberry Pi 3 Model B ARM64 com comunicação real Mac ↔ Pi, status real Linux (`simulated: false`), ACKs correlacionados e recuperação após queda de heartbeat ([docs/PI3_PRIMEIRO_TESTE_2026-11-17.md](docs/PI3_PRIMEIRO_TESTE_2026-11-17.md)).
- **Inicializador unificado** ([inicia_comunicacao.py](inicia_comunicacao.py)): sobe todos os serviços do Mac e da Raspberry Pi 3 em um único comando (Modo 1 local ou Modo 2 competição), com trava contra duplicidade, supervisor remoto com renovação por segundo e encerramento limpo por `Ctrl+C` ([docs/INICIA_COMUNICACAO.md](docs/INICIA_COMUNICACAO.md)).

### Dashboard do Operador (`apps/station/node-red/`)
- **Interface Web moderna servida pelo próprio Node-RED** em `http://127.0.0.1:1880/dashboard`, comunicando em tempo real via WebSocket (`/ws/rover`) e API REST (`/api/rover/snapshot`, `/api/rover/command`, `/api/rover/vision`).
- **Intertravamentos de segurança na UI:** botões direcionais e atalhos `WASD`/setas ficam bloqueados no modo automático; **Espaço** executa parada forçada (`take_control: true`); alternador **Pilotar Rover / Controlar Braço** para as rodas antes da troca; controle *hold-to-run* envia `PARAR` ao soltar tecla, perder foco ou abrir popup.
- **Duas câmeras simultâneas e automáticas:** **Visão Arena** à esquerda e **Visão Rover** ao lado, conectadas por WebRTC/WHEP ao iniciar a comunicação (Arena no modo competição), com reconexão independente e sem preencher rotas. Configurações antigas do navegador não substituem os endereços atuais; a engrenagem permite ajustes temporários. Estados, controles e peça identificada ficam juntos; logs com filtros ocupam a lateral direita em telas largas. Gráficos de bateria/temperatura ficam disponíveis sob demanda.
- **Botão de shutdown da Pi:** instalador do suporte nativo do sistema para OUT no pino físico 11/GPIO17, independente da dashboard, com backup e restauração. Exige conferir a polaridade do botão antes de ativar; essa ligação oferece apenas desligamento. Instalação e ligação em [PI3_BOTAO_ENERGIA.md](docs/PI3_BOTAO_ENERGIA.md).
- **Painel de missão e identificação de peças:** dropdown para escolher a peça desejada da próxima busca, YOLO automático no manual e controle de exibição das caixas, indicador visual verde **(Desejada)** / vermelho **(Indesejável)**, botão **Publicar artefato** e visualização de **AprilTag alvo / Visitadas** com botão de limpeza.
- **Detecta AprilTag na Visão Rover:** detecção automática em BUSCA/APROXIMACAO, com caixas, ID e distância calculados na estação base. O alternador **Caixas AprilTag** mostra/oculta apenas as marcações; o detector para ao sair dessas fases. Sem calibração salva e tamanho real conferido, a distância é provisória. O novo [calibrador](vision/calibrate_camera.py) grava intrínsecos para reutilizar sem as imagens em cada inicialização ([detalhes](vision/README.md#apriltags-na-dashboard-da-estação)).

### Vídeo e Visão Computacional
- **Captura de webcam USB real na Pi 3** (`roboticrover_pi3.camera` + `competition_video.py`): H.264 Constrained Baseline (`640×480` a 15 FPS, GOP 1 s, sem B-frames) enviado por **WebRTC/WHIP (`aiortc`)** para o **MediaMTX** da estação-base, servindo **WHEP** local para a dashboard e fazendo **forwarding WHIP** sem recodificação para o servidor do professor ([docs/PI3_CAMERA.md](docs/PI3_CAMERA.md), [docs/WEBRTC_FORWARD.md](docs/WEBRTC_FORWARD.md)).
- **Inferência YOLO ao vivo na estação-base** (`apps/rover/roboticrover_pi3/station_vision.py`, `station_mission.py`, `rover_navigation.py` e `vision/weights_model.pt`): roda somente no manual autorizado, confirma detecção após 3 quadros consistentes, traduz as 6 classes do modelo para o contrato oficial e gerencia fila persistente de publicações (`.runtime/vision-publications.json`) e tags visitadas (`.runtime/visited-tags.json`).
- **Controlador proporcional de aproximação por AprilTag** ([vision/seguidor_apriltag_pi3.py](vision/seguidor_apriltag_pi3.py) e [vision/main_tracker.py](vision/main_tracker.py)): cinemática diferencial, zona morta de PWM, parada a 15 cm, timeout visual de 400 ms e 7 testes unitários ([vision/README.md](vision/README.md)).

### Integração de Competição (`rover04`)
- **Agente MQTT da competição** (`competition_rover.py`), **ponte MQTT da estação** (`competition_station.py`), **estação WebRTC** (`competition_forward.py`) e **detector CLI** (`vision/competition_detect.py`), implementando todos os tópicos de `rover/rover04/#` e assinatura de `arena/state` ([docs/COMPETICAO_ROVER04.md](docs/COMPETICAO_ROVER04.md)).

### Firmware e Ponte de Tração Manual
- **Controle integrado RR2:** dashboard → Pi → Mega, com rampa de PWM, watchdog, encoders NXT e ângulos S1..S4 via ArbotiX quando necessário. Compilado para Mega 2560; montagem e calibração física pendentes ([guia RR2](docs/CONTROLE_INTEGRADO_RR2.md)).
- **Ponte USB serial opt-in** (`apps/rover/roboticrover_pi3/motors.py`) e **firmware seguro de tração** (`firmware/arduino-mega/rover_manual/rover_manual.ino` + `rover_protocol.h`): protocolo ASCII `RR1` com CRC-16, sessão/sequência, watchdog independente no Mega e perfis selecionáveis para **DRV8833** (`ROVER_DRIVER=1`) e **L298N** (`ROVER_DRIVER=2`), compilados com Arduino CLI e validados em 29 testes contra Mega virtual ([docs/CONTROLE_MANUAL_MOTORES.md](docs/CONTROLE_MANUAL_MOTORES.md)).
- **Sketches de bancada e testes individuais** em `firmware/arduino-mega/` (`CodeMegaTestV1.0`, `controle_l298n_mega`, `skecth_nzt` para LEGO NXT + encoders, `sketch_MG996R`, `sketch_SG90`, `sketch_4Servos`) e `firmware/arbotix-board/` (`CodeArbotixTestV1.0` para servos DYNAMIXEL AX-12A) — ver [firmware/firmware.md](firmware/firmware.md).

---

## 5. O que Deve Ser Feito (Pendências e Próximos Passos)

### Prioridade Alta (Hardware em Bancada e Segurança Física)
- [ ] **Ensaio físico integrado (`sketch_TodosServos`/RR2):** conferir DRV8833, pinagem e fontes; gravar o firmware no Arduino Mega 2560, testar com as rodas fora do chão (`MOTOR_BACKEND=serial`), calibrar sentido das rodas, PWM seguro, tempo de parada real e validar o watchdog de ≤ 0,5 s cortando o enlace.
- [ ] **Chave física de emergência:** instalar corte físico de potência dos motores independente de software/MQTT.
- [ ] **Encoders e controle de velocidade:** validar a leitura por interrupção dos encoders NXT no firmware RR2 e calibrar cinemática `(v, ω)` / PID de roda.
- [ ] **Atuação real do manipulador (braço e garra):** fechar a arquitetura final (ArbotiX-M com AX-12A e/ou servos MG996R/SG90), calibrar limites angulares e validar os comandos RR2 de juntas da dashboard até o microcontrolador, mantendo a tração parada durante o controle do braço.

### Prioridade Alta (Autonomia, Visão e Telemetria Real)
- [ ] **Integrar busca e aproximação autônoma física (`tag25h9`):** calibrar intrinsecamente a webcam real, conectar o detector de AprilTags ao controle de busca/aproximação na Pi e chamar `RoverMqtt.complete_approach(tag, search_id)` somente após confirmação física de chegada/parada.
- [ ] **Retorno autônomo até a área de descarga:** implementar navegação autônoma após a captura para conquistar o bônus de autonomia e evitar penalidade de pilotagem manual em `NAVEGACAO`.
- [ ] **Telemetria real de bateria e temperatura:** implementar produtor real escrevendo medições de tensão (`v`), porcentagem (`pct`) e corrente (`i`) em `.runtime/competition/battery.json` (substituindo dados simulados).
- [ ] **Validação do modelo YOLO na arena real:** testar o `weights_model.pt` sob a iluminação/fundo oficiais da arena e confirmar aceitação da classe `dados` no servidor do professor.

### Prioridade Média (Homologação, Testes e Operação)
- [ ] **Homologação oficial na rede da arena (`rover04`):** executar os 8 itens da seção 6 do contrato junto ao juiz na rede oficial (`192.168.50.3`), verificando MQTT, vídeo WHIP sem listras (< 0,5 s), detecções e homem-morto físico.
- [ ] **Atualizar 3 testes unitários após a entrega mais recente (`d05f43d`):**
  - `tests/test_inicia_comunicacao.py`: atualizar a lista esperada de serviços locais para incluir `"visao"` (`["mqtt", "video", "visao", "dashboard", ...]`).
  - `apps/rover/tests/test_mqtt_smoke.py`: atualizar a contagem esperada de assinaturas MQTT de `3` para `4` (devido à nova assinatura `rover/cmd/navigation`).
- [ ] **Produção e resiliência:** configurar serviços `systemd` na Pi (se desejado para boot automático), habilitar autenticação/ACL/TLS no Mosquitto fora do ambiente local ([docs/seguranca.md](docs/seguranca.md)) e configurar CI automatizado.

---

## 6. Inicialização Rápida com `inicia_comunicacao.py` (Mac + Raspberry Pi 3)

Para subir **toda a estação-base e a Raspberry Pi 3** (Mosquitto, Node-RED/Dashboard, MediaMTX WebRTC, YOLO na estação, cliente do Rover e webcam da Pi) com um único comando na raiz do repositório:

```bash
.venv/bin/python inicia_comunicacao.py
```

O menu solicitará:
- **`1`** — Servidor do professor não é alcançável (**comunicação local**).
- **`2`** — Servidor do professor é alcançável (**modo competição `rover04`**; requer `.env` configurado com `COMPETITION_HOST`, `COMPETITION_TEAM` e `COMPETITION_PASSWORD`).
- **`3`** — Conectar somente a Pi à **LabIoT**, sem iniciar os serviços do Rover.
- **`4`** — Conectar somente a Pi à **ARENA-5G**, sem iniciar os serviços do Rover.

No modo automático de rede, a Pi prioriza **ARENA-5G** e usa **LabIoT** como fallback. As opções 3/4 fixam a escolha até reiniciar ou voltar ao automático. Exigem a instalação única do serviço de rede na Pi; veja [PI3_WIFI_ARENA.md](docs/PI3_WIFI_ARENA.md).

Opções úteis:
```bash
# Informar IP explícito da Raspberry Pi 3 (quando mDNS puc.local não resolver)
.venv/bin/python inicia_comunicacao.py --pi puc@192.168.1.113

# Testar o plano de comandos sem iniciar processos
.venv/bin/python inicia_comunicacao.py --mode 1 --dry-run --mac-ip 192.168.1.36

# Habilitar tração física via USB serial no futuro ensaio de bancada
.venv/bin/python inicia_comunicacao.py --motor-backend serial --serial-port /dev/serial/by-id/IDENTIFICADOR_REAL --motor-pwm 80
```

Pressione **`Ctrl+C`** no terminal para encerrar ordenadamente os processos da Pi e da estação. Detalhes completos em [docs/INICIA_COMUNICACAO.md](docs/INICIA_COMUNICACAO.md).

---

## 7. Instalação e Execução por Sistema Operacional (Com e Sem Docker)

Os passos abaixo servem para rodar o ambiente de desenvolvimento/simulação em qualquer computador (**Windows**, **macOS** ou **Linux**), com ou sem Docker.

### Extras opcionais do pacote Python (`pyproject.toml`)
- `.[dev]`: testes (`pytest`, `PyYAML`, `websocket-client`).
- `.[competition-video]`: cliente WebRTC `aiortc`.
- `.[competition-vision]`: YOLO (`ultralytics`, `numpy`, `opencv-python` compatível com macOS Intel).
- `.[motor-control]`: ponte serial `pyserial` (para a Pi com Arduino Mega).

### 7.1. Windows (PowerShell)

Abra o PowerShell na raiz do repositório (`cd C:\caminho\para\RoboticRover`).

- **Com Docker:**
  ```powershell
  winget install Python.Python.3.12
  # Instale e inicie o Docker Desktop (WSL 2) antes dos comandos abaixo:
  if (!(Test-Path .env)) { Copy-Item .env.example .env }
  if (!(Test-Path .venv)) { py -m venv .venv }
  .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
  docker compose up -d --force-recreate node-red-init node-red
  .\.venv\Scripts\python.exe -m rover
  ```

- **Sem Docker (Mosquitto + Node-RED nativos):**
  ```powershell
  winget install Python.Python.3.12 OpenJS.NodeJS.LTS EclipseFoundation.Mosquitto
  # Reabra o PowerShell e instale o Node-RED:
  npm install -g --unsafe-perm node-red
  if (!(Test-Path .env)) { Copy-Item .env.example .env }
  if (!(Test-Path .venv)) { py -m venv .venv }
  .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
  ```
  Execute em 3 terminais na raiz do projeto:
  1. `& "C:\Program Files\mosquitto\mosquitto.exe" -c infra\mqtt\mosquitto.conf -v`
  2. `node-red --settings apps\station\node-red\settings.js apps\station\node-red\flows.json`
  3. `.\.venv\Scripts\python.exe -m rover`

### 7.2. macOS (Terminal / Homebrew)

- **Com Docker:**
  ```bash
  brew install python
  brew install --cask docker
  # Abra Docker.app e aguarde inicializar
  [ -f .env ] || cp .env.example .env
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/python -m pip install -e ".[dev]"
  docker compose up -d --force-recreate node-red-init node-red
  .venv/bin/python -m rover
  ```

- **Sem Docker (Mosquitto + Node-RED nativos):**
  ```bash
  brew install python mosquitto node
  npm install -g --unsafe-perm node-red
  [ -f .env ] || cp .env.example .env
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/python -m pip install -e ".[dev,competition-video,competition-vision]"
  ```
  Para simulação manual em 3 terminais (ou use `inicia_comunicacao.py` quando houver Pi 3):
  1. `mosquitto -c infra/mqtt/mosquitto.conf -v` *(ou `.venv/bin/mosquitto -c infra/mqtt/mosquitto.local.conf`)*
  2. `node-red --settings apps/station/node-red/settings.js apps/station/node-red/flows.json`
  3. `.venv/bin/python -m rover`

### 7.3. Linux (Ubuntu/Debian, Fedora, Arch e Raspberry Pi OS)

- **Com Docker:**
  ```bash
  sudo apt update && sudo apt install -y python3 python3-venv python3-pip
  # Instale Docker Engine + Compose v2 (docs.docker.com/engine/install/)
  [ -f .env ] || cp .env.example .env
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/python -m pip install -e ".[dev]"
  docker compose up -d --force-recreate node-red-init node-red
  .venv/bin/python -m rover
  ```

- **Sem Docker (Nativo):**
  - Ubuntu/Debian: `sudo apt update && sudo apt install -y python3 python3-venv python3-pip mosquitto mosquitto-clients nodejs npm && sudo npm install -g --unsafe-perm node-red`
  - Fedora: `sudo dnf install -y python3 python3-pip mosquitto nodejs npm && sudo npm install -g --unsafe-perm node-red`
  - Arch: `sudo pacman -S python python-pip mosquitto nodejs npm && sudo npm install -g --unsafe-perm node-red`
  - Execute em 3 terminais:
    1. `mosquitto -c infra/mqtt/mosquitto.conf -v`
    2. `node-red --settings apps/station/node-red/settings.js apps/station/node-red/flows.json`
    3. `.venv/bin/python -m rover`

### 7.4. Instalação na Raspberry Pi 3

Na Raspberry Pi 3 (via SSH), use o ambiente isolado de `apps/rover/`:
```bash
cd /home/puc/RoboticRover
python3 -m venv apps/rover/.venv
apps/rover/.venv/bin/python -m pip install -e ".[competition-video]"
# Para o futuro ensaio físico com Arduino Mega:
# apps/rover/.venv/bin/python -m pip install -e ".[motor-control]"
```
Consulte [docs/PI3_MQTT.md](docs/PI3_MQTT.md) e [docs/PI3_CAMERA.md](docs/PI3_CAMERA.md) para detalhes de câmera, FFmpeg e variáveis de ambiente na placa.

---

## 8. Como Operar, Visualizar e Testar

### 8.1. Endpoints Locais da Estação-Base

| Recurso | URL | Descrição |
| --- | --- | --- |
| **Dashboard do Operador** | <http://127.0.0.1:1880/dashboard> | Vídeo POV + Arena, controles, missão YOLO, estado, ACK e logs |
| **Editor Node-RED** | <http://127.0.0.1:1880/#flow/rover-tab> | Fluxo MQTT visual, nós Inject e painel Debug |
| **Player WebRTC Local (MediaMTX)** | <http://127.0.0.1:8890/rover/rover04> | Stream direto do POV da Pi (WHEP em `.../whep`) |
| **Snapshot JSON da Estação** | <http://127.0.0.1:1880/api/rover/snapshot> | Estado atual, telemetria e histórico recente |
| **WebSocket Tempo Real** | `ws://127.0.0.1:1880/ws/rover` | Envelopes MQTT e envio de comandos |

### 8.2. Fluxo de Operação na Dashboard

1. **Verifique o topo:** conexão WebSocket ativa, Rover `ONLINE` e stream da **Visão Rover** ativo.
2. **Prepare a missão:** abra **Busca ⚙** no cartão **Velocidade**, escolha a **Peça da próxima busca** no dropdown (ou *Qualquer peça*) e clique em **BUSCA**.
3. **Entrada em modo manual:** clique em **MANUAL** ou pressione **Espaço** (solicita `PARAR` com `take_control: true` e aguarda autorização do Rover).
4. **Identificação YOLO:** ao entrar no manual, o modelo carrega e a identificação liga automaticamente. O alternador **Caixas das peças** no canto inferior esquerdo mostra/oculta somente as marcações; o modelo continua identificando. Após 3 quadros consistentes de uma única classe, a última peça é salva e o botão **Publicar artefato** é liberado (verde = Desejada; vermelho = Indesejável). Outra classe confirmada substitui a peça salva e permite nova publicação; o último resultado permanece entre etapas e reinícios da estação.
5. **Controle manual:** alterne entre **Pilotar Rover** e **Controlar Braço**. Ajuste os sliders **Linear** e **Angular** de 0% a 100%; cada destino inicia em 40% e mantém valores separados durante a sessão. O Rover usa ↑ para frente, ↓ para ré, ícones curvos para giro no próprio eixo e quatro botões diagonais para curvas; o braço mantém a cruz de setas tradicional. Segure `WASD`/Setas ou os botões direcionais; soltar envia `PARAR`. Pressionar **Espaço** interrompe imediatamente em qualquer modo.

### 8.3. Simulação de Falhas (com `python -m rover`)

```bash
# Injeta falha artificial após 15 s (trava novos movimentos com FAULT_LATCHED)
.venv/bin/python -m rover --seed 42 --fault-after 15

# Encerra abruptamente após 15 s sem DISCONNECT (dispara Last Will no Mosquitto)
.venv/bin/python -m rover --crash-after 15
```

### 8.4. Testes Automatizados

- **Testes unitários e de infraestrutura (sem exigir Mosquitto/Node-RED):**
  ```bash
  .venv/bin/python -m pytest -q -p no:cacheprovider
  ```
  *(No Windows PowerShell: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`).*
  *(Nota: na revisão atual `d05f43d`, a suíte local possui 203 testes aprovados, 16 ignorados por exigirem infraestrutura e 3 testes unitários pendentes de atualização em `test_inicia_comunicacao.py` e `test_mqtt_smoke.py` após a inclusão do serviço `visao` e do tópico `rover/cmd/navigation`).*

- **Testes de visão / AprilTag:**
  ```bash
  .venv/bin/python -m pytest tests/test_vision_apriltag.py -v
  ```

- **Testes de integração MQTT real (com Mosquitto e Node-RED ativos, sem simulador manual aberto):**
  ```bash
  RUN_MQTT_INTEGRATION=1 .venv/bin/python -m pytest -q -p no:cacheprovider -m integration
  ```

- **Testes da tração manual + firmware virtual C++:**
  ```bash
  RUN_MOTOR_INTEGRATION=1 .venv/bin/python -m pytest tests/test_manual_motors.py -v
  ```

- **Teste de UI da Dashboard no Chrome:**
  ```bash
  node tests/dashboard_browser.cjs
  ```

---

## 9. Configuração (`.env`), Tópicos MQTT e Contratos

Todas as variáveis de ambiente estão documentadas em [.env.example](.env.example) (nunca versione `.env` nem senhas):

| Grupo | Variáveis Principais | Uso |
| --- | --- | --- |
| **MQTT Local** | `MQTT_HOST`, `MQTT_PORT`, `MQTT_CLIENT_ID`, `STATION_SOURCE`, `HEARTBEAT_TIMEOUT` | Broker local (`127.0.0.1:1883`), Node-RED (`1880`) e timeout de 4 s |
| **Tração USB (Opt-in)** | `MOTOR_BACKEND=simulation`, `MOTOR_SERIAL_PORT`, `MOTOR_PWM=80`, `MOTOR_LEASE_MS=300` | Habilita RR2 integrado apenas com `MOTOR_BACKEND=serial`; RR1 exige `--motor-firmware traction` |
| **Competição (`rover04`)** | `COMPETITION_HOST`, `COMPETITION_TEAM=rover04`, `COMPETITION_PASSWORD`, `COMPETITION_MQTT_PORT` | Credenciais e endereço do servidor oficial da arena |
| **Visão na Estação** | `STATION_VISION_MODEL`, `STATION_VISION_CONFIDENCE`, `STATION_VISION_DEVICE`, `STATION_TAG_FAMILY=tag25h9` | Configuração do serviço `station_vision.py` e persistência em `.runtime/` |

### Tópicos MQTT Internos (Estação ↔ Rover)

| Tópico | QoS | Retained | Conteúdo |
| --- | --- | --- | --- |
| `rover/estado` | 1 | sim | Estado da FSM, `manual_enabled`, `control_target`, `motion`, `arm_motion` e navegação |
| `rover/telemetria` | 0 | não | Bateria (`%`) e temperatura (`°C`) |
| `rover/alarme` | 1 | não | Código, severidade (`warning`/`critical`) e mensagem |
| `rover/log` | 0 | não | Nível, evento e mensagem |
| `rover/status` | 1 | sim | Disponibilidade (`online`), `simulated: false` na Pi e Last Will |
| `rover/cmd/modo` | 1 | **não** | UUID, `expires_at` (TTL) e modo desejado |
| `rover/cmd/manual` | 1 | **não** | UUID, `expires_at`, `target` (`rover`/`manipulator`), `action`, `duration_ms` |
| `rover/cmd/navigation` | 1 | **não** | Eventos preparados de navegação (`target`, `arrived`, `reset_visits`) |
| `rover/cmd/ack` | 1 | não | Confirmação correlacionada (`command_id`, `accepted`, `reason`, `state`, `execution`) |
| `station/heartbeat` | 1 | **não** | Pulso da estação a cada 1 s com `session_id` |

### Tópicos MQTT Oficiais da Competição (`rover/rover04/#`)

| Tópico | QoS | Retained | Conteúdo |
| --- | --- | --- | --- |
| `rover/rover04/status` | 1 | sim | `"online"` / `"offline"` (Last Will obrigatório) |
| `rover/rover04/state` | 1 | sim | `IDLE`, `BUSCA`, `NAVEGACAO`, `BUSCA_ARTEFATO`, `ARTEFATO_ENCONTRADO`, `COLETA` |
| `rover/rover04/mode` | 1 | sim | `MANUAL` ou `AUTONOMO` |
| `rover/rover04/battery` | 0 | não | `{"ts", "v", "pct", "i"}` (1–2 Hz) |
| `rover/rover04/detection` | 1 | **não** | `{"ts", "artifact", "conf", "tag"?}` — 1 por identificação válida |
| `rover/rover04/mission` | 1 | sim | Lista opcional de tags (`ENCONTRADA` / `COLETADA`) |
| `rover/rover04/cmd/{vel,stop,mode,arm,gripper}` | 0/1 | **não** | Comandos compatíveis com o contrato da competição |
| `arena/state` | — | sim | Somente leitura (estado da rodada, tempo e manifesto publicados pelo servidor) |

---

## 10. Estrutura do Repositório e Documentação

```text
inicia_comunicacao.py          Iniciador unificado (Mac + Raspberry Pi 3, Modos 1 e 2)
apps/rover/rover/              Simulador completo do Rover (FSM, sensores artificiais, falhas)
apps/rover/roboticrover_pi3/   Cliente real da Pi 3 (MQTT, câmera, WebRTC, competição, visão estação, ponte USB)
apps/station/node-red/         Fluxos Node-RED (flows.json), Dashboard (dashboard.html), settings.js e sync-dashboard.js
vision/                        YOLO (weights_model.pt, competition_detect.py) e seguidor AprilTag (seguidor_apriltag_pi3.py)
firmware/arduino-mega/         sketch_TodosServos (RR2 integrado), rover_manual (RR1), encoders e sketches de bancada
firmware/arbotix-board/        Firmware experimental da ArbotiX-M para servos DYNAMIXEL AX-12A
shared/contracts/              JSON Schema v1 (messages.schema.json) e contrato MQTT_V1.md
infra/mqtt/                    Configurações Mosquitto (desenvolvimento e estação local)
tests/ e apps/rover/tests/     Suítes pytest, unittest, harness C++ do firmware e QA de browser
docs/                          Documentação técnica detalhada
```

### Índice de Documentação

- [Contrato_de_interface_das_equipes.md](Contrato_de_interface_das_equipes.md) — Contrato oficial da competição (regras, pontuação, MQTT, H.264/WHIP e homologação).
- [ROADMAP_CODIGO_ROBOTICROVER_2026-11-16.md](ROADMAP_CODIGO_ROBOTICROVER_2026-11-16.md) — Auditoria comparativa, evidências de testes e roadmap priorizado (`P0`–`P4`).
- [docs/INICIA_COMUNICACAO.md](docs/INICIA_COMUNICACAO.md) — Guia completo do `inicia_comunicacao.py`, fluxo de missão YOLO e publicação de artefatos.
- [docs/COMPETICAO_ROVER04.md](docs/COMPETICAO_ROVER04.md) — Roteiro de preparação e homologação da equipe `rover04`.
- [docs/WEBRTC_FORWARD.md](docs/WEBRTC_FORWARD.md) — Arquitetura WebRTC (WHIP/WHEP) com MediaMTX e forwarding sem recodificação.
- [docs/CONTROLE_MANUAL_MOTORES.md](docs/CONTROLE_MANUAL_MOTORES.md) — Protocolo USB serial `RR1`, perfis DRV8833/L298N e roteiro de bancada.
- [docs/PI3_MQTT.md](docs/PI3_MQTT.md), [docs/PI3_CAMERA.md](docs/PI3_CAMERA.md) e [docs/PI3_PRIMEIRO_TESTE_2026-11-17.md](docs/PI3_PRIMEIRO_TESTE_2026-11-17.md) — Preparação e validação da Raspberry Pi 3 e da webcam USB.
- [docs/protocolo.md](docs/protocolo.md), [docs/seguranca.md](docs/seguranca.md) e [docs/verificacao.md](docs/verificacao.md) — Protocolo MQTT interno, hardening/TLS e registros de verificação.
- [firmware/firmware.md](firmware/firmware.md) e [vision/README.md](vision/README.md) — Documentação dos firmwares e da visão computacional.
- [TESTE_COMUNICACAO.md](TESTE_COMUNICACAO.md) — Guia passo a passo de teste de comunicação em laboratório.
