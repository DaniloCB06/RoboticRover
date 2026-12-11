# Iniciar toda a comunicação

Na raiz do projeto no Mac:

```bash
.venv/bin/python inicia_comunicacao.py
```

Essa execução já habilita controle físico **serial**, firmware **integrado RR2**,
porta USB **automática**, PWM máximo **255**, câmera do Rover, visão na estação
e dashboard. No manual, os sliders iniciam em 40%, correspondentes a PWM 102 no Rover.
No automático, usam as referências salvas; inicialmente, linear 160 e angular 65.
Os comandos de movimento continuam sendo enviados pelo operador na dashboard.
O PWM das rodas é aplicado diretamente aos dois lados na mesma atualização,
sem rampa de aceleração. Os sentidos corrigidos valem para botões, setas e WASD.

O modo de rede é **automático**, sem menu: se o servidor configurado do professor
responder nas portas MQTT e WHIP, usa competição; caso contrário, usa comunicação
local. Se o Mac alcançar o professor mas a Pi não alcançar o broker, a inicialização
automática também recua para local. Não muda o Wi-Fi das máquinas. A escolha vale
pela execução; oscilações posteriores seguem a recuperação do modo já selecionado.

Para escolher explicitamente, use `--mode 1` (local), `--mode 2` (professor),
`--mode 3` (somente Wi-Fi LabIoT) ou `--mode 4` (somente Wi-Fi ARENA-5G).
`--mode menu` abre o menu anterior:

```text
1 = servidor do professor não é alcançável (comunicação local)
2 = servidor do professor é alcançável (modo competição)
3 = conectar somente o Wi-Fi da Pi à LabIoT
4 = conectar somente o Wi-Fi da Pi à ARENA-5G
```

O modo 2 depende somente de acesso ao MQTT e ao WHIP do professor pela rede local. O professor pode estar sem internet. Se o Wi-Fi dele estiver desligado e não houver outro caminho pela rede (por exemplo, Ethernet), use o modo 1. Os modos 1 e 2 não consultam sites externos, não baixam pacotes e não trocam o Wi-Fi de nenhuma máquina.

As opções **3** e **4** alteram somente a rede da Pi e encerram, sem iniciar os serviços do Rover. Exigem a instalação única de `infra/network` com sudo na Pi. A seleção manual vale até reiniciar ou voltar ao automático; se a rede escolhida estiver fora de alcance, a conexão atual é preservada. No automático, a Pi prioriza ARENA-5G e usa LabIoT como fallback. A instalação, as permissões restritas e a restauração estão em [PI3_WIFI_ARENA.md](PI3_WIFI_ARENA.md).

Por padrão, o script conecta a `puc@puc.local`, solicita a senha SSH no próprio terminal e obtém o IP do Mac pela conexão. Não é necessário preparar uma sessão SSH compartilhada. Para informar o endereço atual da Pi:

```bash
.venv/bin/python inicia_comunicacao.py --pi puc@192.168.1.113
```

Se o usuário ou caminho do projeto na Pi forem diferentes, use `--pi usuario@IP` e `--pi-dir /caminho/absoluto/RoboticRover`. `--mac-ip` permite informar o IPv4 do Mac quando necessário.

O iniciador usa `MOTOR_BACKEND=serial` por padrão, independentemente de um `.env` remoto antigo. Sem Mega conectado, mantém a aplicação ativa e tenta reconectar automaticamente. Uma porta ambígua exige `--serial-port`; firmware incompatível continua impedindo atuação física. Não troca silenciosamente para simulação. Para usar somente simulação, execute `.venv/bin/python inicia_comunicacao.py --motor-backend simulation`. Para o controle integrado com o Mega preparado, consulte [RR2](CONTROLE_INTEGRADO_RR2.md). O ensaio legado RR1 exige `--motor-firmware traction --motor-pwm 80`, pois continua limitado a PWM 120. As opções `--invert-left` e `--invert-right` ajustam o sentido das rodas. Isso vale nos modos local e competição.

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

A dashboard recebe WHEP local nos dois modos. Abra `http://127.0.0.1:1880/dashboard` ou o player `http://127.0.0.1:8890/rover/rover04`. A **Visão Rover** conecta automaticamente ao endereço da execução atual, sem preencher rotas. Endereços antigos e desconexões salvos no navegador são ignorados.

As visões **Arena** e **Rover** ficam abertas simultaneamente, sem troca de abas. No modo 2, a Arena conecta automaticamente ao WHEP oficial em `http://<COMPETITION_HOST>:8889/arena/whep`, sem depender do player externo. No modo 1, somente o Rover tem transmissão automática; o painel da Arena informa que ela está disponível no modo competição. Cada conexão tenta novamente enquanto aguarda o vídeo e reconecta se ficar sem novos quadros por 12 segundos. A dashboard consulta as rotas atuais a cada 10 segundos, permitindo acompanhar reinícios dos serviços sem reconfigurar a página.

A engrenagem permite **Usar conexão automática**, ajustar uma URL temporariamente ou **Pausar nesta página**. Ajustes e pausas não interrompem a outra câmera e valem apenas na página aberta; recarregá-la restaura a conexão automática das duas câmeras. Em telas largas, a ordem é Arena, Rover, estados/controles e logs na lateral direita. Em telas menores, os painéis se reorganizam sem fechar as transmissões. A coluna de operação reúne os quatro estados, os sliders de velocidade, o direcional, o cartão **Estado atual** com a última peça e o botão de publicação. As confirmações de comandos ficam no registro de operações, com o filtro **Confirmações**.

O botão **⤢** de cada câmera amplia a visão escolhida sobre toda a área esquerda, preservando os controles e os logs. Clique em **⤡** ou pressione **Esc** para restaurar as duas visões. A mudança de layout não reconecta os players. O botão **›** no cabeçalho dos registros recolhe os logs para uma faixa vertical à direita; **‹** expande novamente. Os eventos continuam sendo registrados enquanto o painel está recolhido, e essa preferência fica salva no navegador.

O cartão **Velocidade** tem dois sliders, **Linear** e **Angular**, de 0% a 100%, ambos com padrão **40%** ao abrir/recarregar a página. Ao alternar entre **Pilotar Rover** e **Controlar braço**, os sliders mostram os valores próprios daquele destino, preservados durante a sessão. Linear controla avanço/ré no Rover e subir/descer no braço; angular controla giros no Rover e movimentos laterais no braço. Os valores acompanham cada comando manual, inclusive os enviados por WASD/setas. Alterar um slider sozinho não inicia movimento. As próximas renovações de um movimento mantido usam os novos valores; uma referência final zero solicita parada. Em BUSCA/APROXIMACAO, o cartão muda para **Rover automático**: os sliders selecionam PWM linear e angular de 0 a 255 (100%), com zero pausando a componente. Os valores automáticos são salvos na estação e independem dos manuais. A seleção da peça e as tags permanecem acessíveis pelo botão **Busca ⚙**.

Na tração USB, os sliders usam a escala PWM 0–255: 0% = 0, 40% = 102 e 100% = 255, com o valor visível ao lado de cada slider do Rover. O limite de saída padrão é 255. Um `--motor-pwm` menor limita a saída sem reescalar os sliders, e a interface informa esse limite. Regrave o Mega com o firmware integrado atualizado antes de usar a faixa completa; a versão anterior só aceita até 120. No modo integrado RR2, o braço usa a velocidade angular da junta selecionada. S1/S2 exigem aplicação explícita da referência inicial e S3/S4 usam a posição retornada pela ArbotiX. O painel separa referência de posição medida; detalhes e porta USB em [Controle integrado RR2](CONTROLE_INTEGRADO_RR2.md). Atualize **todo `apps/rover/roboticrover_pi3/` na Pi** antes de usar esta dashboard: o iniciador verifica o suporte a velocidades e recusa o cliente antigo, que ignoraria os sliders. Detalhes em [CONTROLE_MANUAL_MOTORES.md](CONTROLE_MANUAL_MOTORES.md).

## Missão, identificação manual e publicação

A detecção AprilTag inicia **automaticamente** em **BUSCA** e **APROXIMACAO**,
com o Rover conectado, e para ao sair dessas fases. O YOLO inicia automaticamente
no manual autorizado. Na **Visão Rover**, **Caixas AprilTag** mostra/oculta caixas,
IDs e distâncias; **Caixas das peças** mostra/oculta as marcações do YOLO. Esses
botões não interrompem os detectores: a identificação e a atualização da última
peça continuam mesmo com as caixas ocultas. As preferências visuais começam
ligadas e ficam salvas separadamente no navegador. Essa opção não inicia o
seguidor nem publica uma identificação de peça. Instalação e limites de
calibração estão em [AprilTags na dashboard](../vision/README.md#apriltags-na-dashboard-da-estação).

O novo `vision/calibrate_camera.py` salva intrínsecos em
`.runtime/camera-calibration.json`, reutilizados sem imagens nas próximas
inicializações. O `main_tracker.py` antigo não salvava sua calibração; sem um
arquivo recuperável, é preciso processar as imagens novamente. O tamanho de tag
de 5 cm e os intrínsecos fixos são provisórios até conferência física.

O iniciador sobe `roboticrover_pi3.station_vision` no Mac. A estação executa o detector e o seguidor `tag25h9` sobre o vídeo WHEP; a Pi transmite a câmera, valida a sessão/prazos e envia PWM ao Mega via RR2. Não executa detecção na Pi. Clicar em BUSCA agora autoriza movimento autônomo. Consulte [Navegação AprilTag](NAVEGACAO_APRILTAG.md) para limites e ajustes.

### Operação atual

1. Abra **Busca ⚙** no cartão **Velocidade** e escolha a **Peça da próxima busca** no dropdown. A opção **Qualquer peça** aceita qualquer classe conhecida. A seleção fica salva na estação e é fixada para o ciclo ao entrar em BUSCA.
2. Clique em **BUSCA**. Primeiro a Pi posiciona Punho em 132,6°, Ombro em 233,7° e Base em 239,3°, mantendo as rodas paradas e sem alterar a garra. Após confirmar a preparação, com imagens/detecções recentes, o Rover gira à esquerda enquanto procura uma tag não visitada. A estação confirma em dois quadros a mais próxima visível, entra em **APROXIMAÇÃO**, alinha e avança. Ao confirmar parada a até **18 cm estimados** (10 cm desejados + 8 cm de margem), registra a visita e entra em **MANUAL** automaticamente. O botão MANUAL ou Espaço permite interromper e assumir antes da chegada; essa interrupção não marca a tag como visitada.
3. Ao entrar no manual, a **Identificação de peças liga automaticamente** e o modelo é carregado na estação, mesmo antes de chegar o primeiro quadro. O alternador **Caixas das peças**, no canto inferior esquerdo, controla somente a visualização; ocultar caixas não pausa o modelo. YOLO roda apenas na estação e só infere enquanto a fase manual está autorizada. Há um quadro mais recente disponível e uma inferência em andamento, sem acumular fila. A câmera da arena permanece independente.
4. Após reconhecer uma única classe em três quadros distintos, a estação salva a última peça identificada e habilita **Publicar artefato**. Outra classe confirmada substitui a peça salva e habilita uma nova publicação, inclusive se a anterior já tiver sido enviada. A ausência momentânea da peça na imagem ou a ocultação das caixas não apaga o resultado salvo. O cartão **Estado atual** mostra a peça traduzida e a confiança: verde com **(Desejada)** quando corresponde à escolha do ciclo; vermelho com **(Indesejável)** quando difere. A classe efetivamente identificada é publicada, inclusive quando indesejável; a seleção do dropdown nunca substitui o resultado do modelo.
5. Clique em **Publicar artefato** para solicitar o envio. No modo local, o botão se chama **Registrar identificação (local)** e não contata o professor. Se sair do manual para BUSCA, ESPERA ou outra etapa sem clicar, a última identificação confirmada é solicitada automaticamente. Se nunca houve identificação válida, o log informa que não há artefato para publicar; nenhuma classe é inventada.

Soltar teclas, parar as rodas e alternar entre Rover e braço preservam a fase manual. Assim, esses comandos não publicam a identificação prematuramente. ESPERA termina a fase e revoga a autorização; MANUAL solicita a sequência de parada e autorização novamente. Cada nova sessão manual liga a inferência automaticamente. Recarregar a página preserva a sessão do servidor; reiniciar a estação restaura a última peça salva.

### Publicação e tópicos

No modo 2, a estação publica diretamente em `rover/<COMPETITION_TEAM>/detection`, com **QoS 1 e sem retain**:

```json
{"ts":1790000000000,"artifact":"cilindro","conf":0.87,"tag":4}
```

O exemplo ilustra o formato. O serviço gera `ts` no momento do envio e usa a menor confiança dos três quadros. `tag` só é incluída quando o Rover informou um alvo; entrar manualmente sem uma tag não inventa numeração. Cada solicitação guarda uma cópia da peça e da confiança no momento do clique ou do envio automático. Reconhecer outra classe atualiza a última peça salva, mas não altera mensagens já solicitadas ou enviadas. Enquanto continuar a mesma classe no mesmo contexto de busca/manual, novos quadros e oscilações de confiança não habilitam reenvios. O cartão pode atualizar a confiança atual; o tooltip preserva a confiança usada na publicação anterior.

A última peça confirmada, sua confiança, o alvo/contexto, as solicitações e a escolha da próxima peça ficam em `.runtime/vision-publications.json` no Mac. A identificação é gravada antes da publicação e continua salva ao trocar de etapa, ocultar as caixas ou reiniciar a estação. A chave `last_detection` mantém o resultado mais recente separadamente do histórico de envios. Sem conexão com o professor, a solicitação aguarda a conexão e o `arena/state` da rodada. Solicitações associadas a outra rodada são canceladas; não são reaproveitadas na rodada seguinte. Uma publicação aceita para envio pelo MQTT usa expiração de oito segundos. Se o processo reiniciar antes de conhecer o resultado do envio, ela aparece como **Envio sem confirmação**, sem retransmissão automática pela aplicação para evitar duplicação.

O cartão e os logs distinguem **Pronto para publicar**, **Publicação aguardando servidor**, **Aguardando confirmação** e **Recebido pelo broker do professor**. O PUBACK confirma o recebimento pelo broker, não pontuação do juiz. A Pi também observa `rover/<id>/detection` para atualizar seu estado de identificação quando a tag corresponde ao alvo atual. Todos os tópicos externos da equipe permanecem em `rover/<id>/#`.

### AprilTags visitadas e navegação automática

A dashboard mostra **AprilTag alvo** e **Visitadas**. A lista pertence à Pi, persiste em `.runtime/visited-tags.json` e pode ser limpa em ESPERA. O alvo fica travado durante a aproximação e tags visitadas são excluídas da próxima escolha. A mais próxima é escolhida entre as tags visíveis, não entre locais desconhecidos da arena. A peça desejada não altera a escolha da tag: a identificação da peça continua apenas no manual.

`RoverMqtt.complete_approach(tag, search_id, distance_m=...)` verifica estado, sessão, alvo e heartbeat, pede parada, grava a visita e entra diretamente em `CAPTURA_MANUAL` com o manipulador selecionado. A estação confirma chegada por pelo menos três quadros distintos durante 300 ms; a Pi exige parada por pelo menos 200 ms. A distância é relativa ao centro óptico da câmera, sem compensação geométrica do para-choque.

Os comandos usam `rover/cmd/navigation` local ou `rover/<id>/cmd/rr/navigation` na arena: `target`, `drive`, `stop`, `arrived` e `reset_visits`. O envelope automático expira em 500 ms; a execução usa lease de até 300 ms, reduzida pela idade da referência/quadro e pelo transporte. A Pi rejeita ciclos, sequências e quadros antigos. O watchdog do Mega continua independente. A estação aguarda o ACK de cada referência automática, sem enfileirar movimentos, e usa uma imagem nova na próxima decisão. Detalhes em [protocolo.md](protocolo.md#missão-manual-e-navegação-apriltag).

A API da dashboard mantém `GET /api/rover/vision` e aceita os seguintes corpos em `POST /api/rover/vision`:

| Operação | JSON |
| --- | --- |
| Escolher peça da próxima busca | `{"action":"select","artifact":"cilindro"}`; `null` aceita qualquer peça |
| Publicar identificação confirmada | `{"action":"publish"}` |
| Solicitar limpeza das visitadas | `{"action":"clear_visits"}` |

Os detectores são automáticos por fase. Os POST legados com `enabled:false` retornam HTTP 409; `enabled:true` é aceito somente na fase correspondente, sem alterar a ativação automática. Os botões de caixas apenas alteram a visualização local e não chamam a API.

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

## Recuperação do controle manual

Uma recusa de comando por falta de referência/retorno de uma junta não fecha a
serial nem revoga o manual. A dashboard informa a indisponibilidade da junta;
as demais juntas e as rodas continuam acessíveis. Os AX-12 ainda precisam de
retorno válido para o Mega executar o movimento; a interface permite tentar
novamente sem reiniciar a aplicação. Uma junta sem referência conhecida não
recebe um ângulo inventado.

Se o enlace USB com o Mega falhar, a Pi cancela a autonomia e interrompe em
ESPERA com acesso ao manual, sem registrar chegada. Se já estava no manual,
preserva esse modo enquanto a estação está conectada. Uma nova conexão tenta
HELLO, DISARM, CAPS e STATE em segundo plano, com intervalo de 3 segundos após
cada tentativa. A dashboard e o cliente MQTT continuam ativos durante o reset e
a negociação; não é necessário reiniciar o iniciador. A recuperação não envia
ARM, PWM ou referências de servo automaticamente.

Durante a indisponibilidade do Mega, a seleção de MANUAL, PARAR e ESPERA pode
ser aceita em software com `execution: not_dispatched`; os movimentos são
rejeitados como `motor_serial_reconnecting`, sem fila para executar depois.
Ao perder/recuperar a serial, a dashboard solta os comandos mantidos e exige
uma nova ação do operador. Alarmes são exibidos, mas não alteram por conta
própria a autorização confirmada pelo Rover. O botão MANUAL também permite
renovar a autorização quando o estado já aparece como Manual.

Sem Pi/rede/heartbeat ou sem enlace físico disponível não há como executar
movimentos. Os prazos dos comandos, CRC e watchdog do Mega continuam ativos.
A recuperação de USB não repete movimentos anteriores nem retoma a busca.

## Encerramento e recuperação

Mantenha o terminal do script aberto. **Ctrl+C**, SIGTERM e SIGHUP iniciam o encerramento: o supervisor da Pi recebe a parada, encerra os processos de Rover, webcam/FFmpeg e publicador, e confirma o resultado; depois o script fecha os grupos de processos locais e a sessão SSH que criou. Processos que não respondem ao encerramento normal são finalizados após o prazo de espera. Não são abertas janelas adicionais do Terminal.

O supervisor da Pi recebe uma renovação a cada segundo, inclusive durante a confirmação de inicialização, e confirma o recebimento a cada cinco segundos. Uma ausência de confirmação por 12 segundos gera um aviso; uma oscilação breve de rede não reinicia imediatamente câmera e cliente do Rover. Se a estação parar de renovar a sessão por mais de **45 segundos**, o supervisor encerra os serviços que iniciou. O SSH tolera até 12 verificações de cinco segundos sem resposta. Fechar o canal ou enviar Ctrl+C continua solicitando encerramento imediato, sem esperar esse prazo. Uma falha em um serviço da Pi também encerra os demais serviços remotos daquela execução.

Esse prazo controla somente a vida dos processos. Não amplia a validade dos comandos, o heartbeat que autoriza movimentos ou o watchdog físico dos motores. Durante uma interrupção, a tração continua sujeita aos mesmos limites de parada. O arquivo `*-ssh.log` registra `gap_s` (intervalo das renovações recebidas pela Pi), `station_keepalive_gap_s` (atraso no envio pelo iniciador) e `keepalive_ack_delayed_s` (ausência de confirmação), permitindo distinguir pausas locais de atrasos no canal SSH.

Se a sessão SSH encerrar ou deixar de aceitar renovações, o iniciador mantém **Mosquitto, vídeo, visão, ponte MQTT e dashboard no Mac** abertos e tenta recuperar a comunicação. Antes de iniciar outra sessão de serviços, verifica novamente a instalação, a câmera e a ausência de processos/portas já ocupados na Pi. Assim, aguarda o supervisor anterior encerrar e não cria instâncias duplicadas nem encerra serviços de outra execução. A Pi pode continuar indisponível por falha de rede, energia ou sistema; nesse caso, o terminal informa a pendência e repete a tentativa. **Ctrl+C** encerra também essa espera.

A reconexão reutiliza o compartilhamento SSH enquanto ele estiver disponível. Se a conexão autenticada tiver sido perdida e não houver autenticação por chave, a Pi poderá solicitar a senha novamente no mesmo terminal. A senha não é salva. Após recuperar a Pi, os clientes são iniciados com seus estados e autorizações iniciais; comandos de movimento anteriores não são reenviados. O operador deve solicitar **MANUAL** ou **BUSCA** novamente.

A configuração de inicialização é preservada antes da primeira sincronização de relógio. Se a Pi não responder nessa etapa, o iniciador mantém os serviços do Mac ativos e tenta novamente com a mesma configuração. Cada tentativa obtém uma nova referência de tempo; os serviços da Pi só são iniciados após uma sincronização válida.

Se a verificação inicial da instalação exceder 25 segundos ou o SSH perder a conexão, o terminal mostra **Inicialização aguardando a Pi** e repete a consulta, sem imprimir o comando Python remoto inteiro. Nessa etapa, os serviços locais ainda não foram iniciados. Erros confirmados de instalação, câmera ou porta serial continuam sendo informados ao operador. As consultas SSH e a espera pela sincronização aceitam **Ctrl+C** sem aguardar todo o timeout. A abertura do canal de sincronização aceita até 15 segundos; a exigência de precisão das amostras de relógio permanece a mesma.

As mensagens e erros do SSH ficam em `.runtime/comunicacao-DATA-HORA-PID-ssh.log`, junto dos logs locais. O terminal inclui o código de saída do SSH; quando o supervisor identifica a queda de um serviço, informa seu código e o caminho do log correspondente na Pi. A mensagem de confirmação de encerramento remoto inclui o motivo. Se a rede cair durante a parada, o Mac informa quando não recebeu a confirmação da Pi; confira os processos na placa depois de reconectar. Para desligar a economia de energia do Wi-Fi da Pi sem trocar de rede ou interromper a conexão, consulte [Estabilidade do Wi-Fi](PI3_WIFI_ARENA.md#estabilidade-do-wi-fi).

O iniciador recusa portas ocupadas no Mac e processos do Rover já ativos na Pi, em vez de fechar serviços de outra execução. Pare as execuções manuais anteriores primeiro. A verificação TCP permite reutilizar portas com conexões antigas em `TIME_WAIT` e diferencia erros de acesso de uma porta realmente ocupada. Ele mantém uma trava local e uma trava na Pi para evitar duas instâncias simultâneas.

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
