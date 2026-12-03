# Iniciar toda a comunicação

Na raiz do projeto no Mac:

```bash
.venv/bin/python inicia_comunicacao.py
```

O menu solicita:

```text
1 = servidor do professor não é alcançável (comunicação local)
2 = servidor do professor é alcançável (modo competição)
```

O modo 2 depende somente de acesso ao MQTT e ao WHIP do professor pela rede local. O professor pode estar sem internet. Se o Wi-Fi dele estiver desligado e não houver outro caminho pela rede (por exemplo, Ethernet), use o modo 1. O programa não consulta sites externos, não baixa pacotes e não troca o Wi-Fi de nenhuma máquina.

Por padrão, o script conecta a `puc@puc.local`, solicita a senha SSH no próprio terminal e obtém o IP do Mac pela conexão. Não é necessário preparar uma sessão SSH compartilhada. Para informar o endereço atual da Pi:

```bash
.venv/bin/python inicia_comunicacao.py --pi puc@192.168.1.113
```

Se o usuário ou caminho do projeto na Pi forem diferentes, use `--pi usuario@IP` e `--pi-dir /caminho/absoluto/RoboticRover`. `--mac-ip` permite informar o IPv4 do Mac quando necessário.

Por padrão, o iniciador força `MOTOR_BACKEND=simulation` na Pi, mesmo que o `.env` remoto contenha uma opção física antiga. Para o teste futuro com o Mega preparado, use `--motor-backend serial --serial-port /dev/serial/by-id/IDENTIFICADOR_REAL` e, opcionalmente, `--motor-pwm 80`, `--invert-left` ou `--invert-right`. Isso vale nos modos 1 e 2. A instalação do extra `motor-control`, a escolha do firmware/pinagem e o roteiro estão em [CONTROLE_MANUAL_MOTORES.md](CONTROLE_MANUAL_MOTORES.md).

## Processos iniciados

| Processo | Modo 1 | Modo 2 |
| --- | --- | --- |
| Mosquitto local, porta 1883 | Sim | Sim |
| Node-RED/dashboard, porta 1880 | Sim | Sim |
| MediaMTX, WHIP/WHEP 8890 e mídia 8190/UDP | Vídeo local | Vídeo local e forwarding ao professor |
| Visão YOLO na estação, API local 8891 | Manual, ativada automaticamente | Manual, ativada automaticamente |
| Ponte MQTT da estação | Não | Sim |
| Cliente do Rover na Pi | `roboticrover_pi3`, broker no Mac por túnel SSH reverso 18883 | `competition_rover`, broker do professor |
| Webcam da Pi | H.264 local a 15 FPS + snapshot a 1 FPS | Mesmo formato |
| Publicador `aiortc` na Pi | WHIP para o Mac | WHIP para o Mac |

A dashboard recebe WHEP local nos dois modos. Abra `http://127.0.0.1:1880/dashboard` ou o player `http://127.0.0.1:8890/rover/rover04`. Se existir uma URL antiga salva na dashboard, escolha WebRTC/WHEP na engrenagem e informe `http://127.0.0.1:8890/rover/rover04/whep`.

## Missão, identificação manual e publicação

O iniciador sobe o serviço `roboticrover_pi3.station_vision` no Mac. A Pi transmite a câmera e continua responsável pela autorização e pela tração manual. A busca física, a seleção automática da AprilTag mais próxima e a aproximação ainda serão integradas; clicar em BUSCA prepara o ciclo, mas não movimenta o Rover. A família definida para essa futura integração é `tag25h9`.

### Operação atual

1. Escolha a **Peça da próxima busca** no dropdown. A opção **Qualquer peça** aceita qualquer classe conhecida. A seleção fica salva na estação e é fixada para o ciclo ao entrar em BUSCA.
2. Clique em **BUSCA** para preparar o ciclo. Como a aproximação ainda não está implementada, entre em **MANUAL** pelo botão ou por Espaço. A estação pede PARAR com `take_control: true`, aguarda a autorização do Rover e então solicita `CAPTURA_MANUAL`.
3. Ao entrar no manual, a **Identificação de peças liga automaticamente** e o modelo é carregado na estação, mesmo antes de chegar o primeiro quadro. O alternador no canto inferior esquerdo permite desligá-la e religá-la. YOLO roda apenas na estação e só infere enquanto a fase manual está autorizada. Há um quadro mais recente disponível e uma inferência em andamento, sem acumular fila. A câmera da arena permanece independente.
4. Após reconhecer uma única classe em três quadros distintos, a estação salva a última peça identificada e habilita **Publicar artefato**. Outra classe confirmada substitui a peça salva e habilita uma nova publicação, inclusive se a anterior já tiver sido enviada. A ausência momentânea da peça na imagem ou o desligamento da inferência não apaga o resultado salvo. O cartão **Estado atual** mostra a peça traduzida e a confiança: verde com **(Desejada)** quando corresponde à escolha do ciclo; vermelho com **(Indesejável)** quando difere. A classe efetivamente identificada é publicada, inclusive quando indesejável; a seleção do dropdown nunca substitui o resultado do modelo.
5. Clique em **Publicar artefato** para solicitar o envio. No modo local, o botão se chama **Registrar identificação (local)** e não contata o professor. Se sair do manual para BUSCA, ESPERA ou outra etapa sem clicar, a última identificação confirmada é solicitada automaticamente. Se nunca houve identificação válida, o log informa que não há artefato para publicar; nenhuma classe é inventada.

Soltar teclas, parar as rodas e alternar entre Rover e braço preservam a fase manual. Assim, esses comandos não publicam a identificação prematuramente. ESPERA termina a fase e revoga a autorização; MANUAL solicita a sequência de parada e autorização novamente. Cada nova sessão manual liga a inferência automaticamente. Recarregar a página preserva a sessão do servidor; reiniciar a estação restaura a última peça salva.

### Publicação e tópicos

No modo 2, a estação publica diretamente em `rover/<COMPETITION_TEAM>/detection`, com **QoS 1 e sem retain**:

```json
{"ts":1790000000000,"artifact":"cilindro","conf":0.87,"tag":4}
```

O exemplo ilustra o formato. O serviço gera `ts` no momento do envio e usa a menor confiança dos três quadros. `tag` só é incluída quando o Rover informou um alvo; entrar manualmente sem uma tag não inventa numeração. Cada solicitação guarda uma cópia da peça e da confiança no momento do clique ou do envio automático. Reconhecer outra classe atualiza a última peça salva, mas não altera mensagens já solicitadas ou enviadas. Enquanto continuar a mesma classe no mesmo contexto de busca/manual, novos quadros e oscilações de confiança não habilitam reenvios. O cartão pode atualizar a confiança atual; o tooltip preserva a confiança usada na publicação anterior.

A última peça confirmada, sua confiança, o alvo/contexto, as solicitações e a escolha da próxima peça ficam em `.runtime/vision-publications.json` no Mac. A identificação é gravada antes da publicação e continua salva ao trocar de etapa, desligar a inferência ou reiniciar a estação. A chave `last_detection` mantém o resultado mais recente separadamente do histórico de envios. Sem conexão com o professor, a solicitação aguarda a conexão e o `arena/state` da rodada. Solicitações associadas a outra rodada são canceladas; não são reaproveitadas na rodada seguinte. Uma publicação aceita para envio pelo MQTT usa expiração de oito segundos. Se o processo reiniciar antes de conhecer o resultado do envio, ela aparece como **Envio sem confirmação**, sem retransmissão automática pela aplicação para evitar duplicação.

O cartão e os logs distinguem **Pronto para publicar**, **Publicação aguardando servidor**, **Aguardando confirmação** e **Recebido pelo broker do professor**. O PUBACK confirma o recebimento pelo broker, não pontuação do juiz. A Pi também observa `rover/<id>/detection` para atualizar seu estado de identificação quando a tag corresponde ao alvo atual. Todos os tópicos externos da equipe permanecem em `rover/<id>/#`.

### AprilTags visitadas e integração futura

A dashboard mostra **AprilTag alvo** e **Visitadas**. A lista pertence à Pi, persiste em `.runtime/visited-tags.json` e pode ser limpa pelo botão **Limpar visitadas**, em ESPERA. Entrar no manual por decisão do operador não marca uma chegada física.

O ponto de integração é `RoverMqtt.complete_approach(tag, search_id)`: o futuro navegador deve primeiro informar o alvo e chamar esse método somente após confirmar a chegada. Ele verifica estado, sessão, tag e heartbeat, pede parada, grava a tag como visitada e entra diretamente em `CAPTURA_MANUAL` com o manipulador selecionado. Tags já visitadas são rejeitadas como novo alvo. Nenhum giro de busca, controle proporcional, cálculo de distância ou movimento de aproximação foi ativado nesta entrega.

Os eventos preparados usam `rover/cmd/navigation` no broker local ou `rover/<id>/cmd/rr/navigation` na arena. Ações: `target`, `arrived` e `reset_visits`; não há ação de tração automática. Cada evento usa envelope v1, UUID, `search_id` da busca informado pelo Rover, `expires_at` de 5 s, `duration_ms: 300` e origem `station-navigation`. `target` e `arrived` exigem `tag`. O Rover publica o ACK e o estado com `navigation_session`, `target_tag` e `visited_tags`. Detalhes em [protocolo.md](protocolo.md#missão-manual-e-eventos-preparados-para-a-navegação).

A API da dashboard mantém `GET /api/rover/vision` e aceita os seguintes corpos em `POST /api/rover/vision`:

| Operação | JSON |
| --- | --- |
| Ligar/desligar YOLO no manual | `{"enabled":true}` / `{"enabled":false}` |
| Escolher peça da próxima busca | `{"action":"select","artifact":"cilindro"}`; `null` aceita qualquer peça |
| Publicar identificação confirmada | `{"action":"publish"}` |
| Solicitar limpeza das visitadas | `{"action":"clear_visits"}` |

### Classes e preparação

| Classe do modelo | Valor enviado em `artifact` / nome no cartão |
| --- | --- |
| `argola_grande` | `argola_grande` / Argola grande |
| `argola_pequena` | `argola_pequena` / Argola pequena |
| `cilindro_com_base` | `cilindro` / Cilindro |
| `paraboloide_hiperbolico` | `hiperboloide` / Hiperboloide |
| `helice` | `exotico` / Exótico |
| `dado_hexagonal` | `dados` / Dados |

`dados` antecipa a atualização do contrato do professor conforme orientação da equipe; sua aceitação e pontuação dependem do servidor. O rótulo original continua nas caixas. `STATION_VISION_LABELS` permite substituir as traduções por um arquivo JSON.

Instale as dependências somente na estação:

```bash
.venv/bin/python -m pip install -e '.[competition-video,competition-vision]'
```

No Mac Intel, o extra restringe NumPy a `>=1.26.4,<2` e OpenCV a `>=4.8,<4.12`, compatíveis com o PyTorch 2.2.2 instalado. Após alterar bibliotecas, reinicie o iniciador. O modelo carrega automaticamente ao entrar no manual e é reutilizado nas entradas seguintes enquanto o serviço permanecer aberto. Logs de visão: `.runtime/comunicacao-DATA-HORA-PID-visao.log`.

Atualize também **todo o diretório `apps/rover/roboticrover_pi3/` na Pi**, incluindo o novo `rover_navigation.py` e os arquivos de controlador/protocolo. O iniciador recusa uma instalação da Pi sem essa integração; atualizar somente a dashboard não atualiza o cliente da placa. Não é necessário calibrar a câmera para esta entrega de identificação e publicação; a calibração/distância da tag serão tratadas ao integrar a aproximação.

Configurações opcionais no `.env`:

```dotenv
STATION_VISION_MODEL=vision/weights_model.pt
STATION_VISION_CONFIDENCE=0.6
STATION_VISION_DEVICE=cpu
STATION_VISION_LABELS=
STATION_PUBLICATIONS_FILE=.runtime/vision-publications.json
STATION_TAG_FAMILY=tag25h9
NAVIGATION_SOURCE=station-navigation
```

## Encerramento e recuperação

Mantenha o terminal do script aberto. **Ctrl+C**, SIGTERM e SIGHUP iniciam o encerramento: o supervisor da Pi recebe a parada, encerra os processos de Rover, webcam/FFmpeg e publicador, e confirma o resultado; depois o script fecha os grupos de processos locais e a sessão SSH que criou. Processos que não respondem ao encerramento normal são finalizados após o prazo de espera. Não são abertas janelas adicionais do Terminal.

O supervisor da Pi recebe uma renovação a cada segundo. Se a estação parar de renová-la por mais de 10 segundos, ele encerra os serviços que iniciou, inclusive quando a conexão de rede fica interrompida. Uma falha em qualquer serviço também encerra os demais serviços daquela execução. Se a rede cair durante a parada, o Mac informa quando não recebeu a confirmação da Pi; confira os processos na placa depois de reconectar. Isso não substitui o watchdog físico dos motores.

O iniciador recusa portas ocupadas no Mac e processos do Rover já ativos na Pi, em vez de fechar serviços de outra execução. Pare as execuções manuais anteriores primeiro. Ele mantém uma trava local e uma trava na Pi para evitar duas instâncias simultâneas.

Os logs ficam em `.runtime/comunicacao-DATA-HORA-PID-NOME.log` no Mac e na Pi. Em uma falha, o terminal mostra o caminho correspondente.

## Preparação necessária

O Mac deve ter `.venv`, Mosquitto em `.venv/bin/mosquitto`, `node-red` no PATH e MediaMTX v1.21.4 em `.runtime/mediamtx-v1.21.4/mediamtx`. A Pi deve conter o projeto atualizado em `/home/puc/RoboticRover`, o ambiente `apps/rover/.venv` com `aiortc`, `av`, `paho-mqtt` e `python-dotenv`, o FFmpeg e a webcam USB no caminho configurado pelo projeto. Esses itens já foram preparados nesta instalação.

Para o modo 2, configure `COMPETITION_HOST`, `COMPETITION_TEAM`, `COMPETITION_PASSWORD` e `COMPETITION_MQTT_PORT` no `.env` da raiz do Mac. O iniciador passa os mesmos valores aos processos da Pi para evitar configurações diferentes. No modo 1, se não existir credencial, ele cria uma credencial temporária somente para o vídeo local.

## Conferir sem iniciar os processos

```bash
.venv/bin/python inicia_comunicacao.py --mode 1 --dry-run --mac-ip 192.168.1.36
.venv/bin/python inicia_comunicacao.py --mode 2 --dry-run --mac-ip 192.168.50.130
.venv/bin/python -m pytest -q tests/test_inicia_comunicacao.py
```

`--mode` pula o menu; `--dry-run` imprime os comandos sem conectar à Pi nem iniciar os serviços. Os testes verificam os dois planos, parada dos filhos, falha de um serviço, perda de entrada SSH, expiração da renovação e preservação de processos que não pertencem ao iniciador.
