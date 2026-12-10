# Visão Computacional e Navegação por AprilTag

Espaço dedicado à captura da webcam, detecção de marcadores AprilTag (`tag25h9`) e cálculo de controle de aproximação do Rover, respeitando a máquina de estados e os contratos versionados em `shared/contracts/`.

## AprilTags na dashboard da estação

O serviço `roboticrover_pi3.station_vision` inicia a detecção AprilTag
**automaticamente** quando o Rover conectado entra em **BUSCA** ou **APROXIMACAO**.
Nenhuma chamada ao detector ocorre em ESPERA, MANUAL, RETORNO ou DEPOSITO.
Ao sair das fases permitidas, o processamento para e os resultados visuais são
removidos. Na próxima busca, a detecção volta automaticamente.

O alternador **Caixas AprilTag**, no canto inferior esquerdo da **Visão Rover**,
mostra ou oculta apenas as caixas, IDs e distâncias. Ele não interrompe a detecção.
**Caixas das peças** faz o mesmo para o YOLO no manual. As duas preferências
começam visíveis, são independentes e ficam salvas no navegador; trocar de fase,
recarregar a página ou ocultar marcações não desliga os detectores nem apaga a
última peça identificada. Os botões visuais só ficam disponíveis nas fases
correspondentes.

A estação recebe o WHEP já usado pelo YOLO, detecta a família `tag25h9` e mostra
caixas amarelas com o ID e a distância em metros do centro óptico da câmera ao
centro de cada tag. A distância usa a norma da translação 3D, não apenas a
profundidade Z. O processamento usa `pupil-apriltags`, como o `main_tracker.py`;
[referência da API](https://pupil-apriltags.readthedocs.io/en/stable/api.html).
O alternador é visual e não habilita a navegação ou o seguidor da Pi. As imagens
enviadas ao professor não recebem as caixas desenhadas no navegador.

Instalação na estação, preservando a versão NumPy/OpenCV compatível com YOLO:

```bash
.venv/bin/python -m pip install -e '.[competition-video,competition-vision,competition-apriltag]'
```

Em plataformas sem wheel compatível, `pupil-apriltags` é compilado na instalação.
Não é necessário instalar esse extra na Pi para a visualização da dashboard.

### Calibração e escala da distância

O `main_tracker.py` existente executa `calibrate_camera()` em cada inicialização,
procura `*.jpg` no diretório de execução e devolve a matriz/distorção somente em
memória. Ele não salva esses dados. Os parâmetros `[600,600,320,240]` do seguidor
são fixos; não demonstram que a câmera já foi calibrada. Neste clone não havia
imagens de calibração nem arquivos salvos de intrínsecos.

Se houver uma calibração salva em outro computador ou na Pi, reutilize seus
valores. Caso contrário, forneça novamente as imagens originais do tabuleiro da
mesma câmera ou capture novas imagens. O comando abaixo calcula uma vez e grava
um JSON reutilizável, sem abrir a webcam ou mover o Rover:

```bash
.venv/bin/python vision/calibrate_camera.py --images '/caminho/das/imagens/*.jpg'
```

O padrão é um tabuleiro com **8 × 5 cantos internos**, igual ao código existente;
use `--columns`/`--rows` para outro tabuleiro. Use várias posições e inclinações,
mantendo câmera, foco e proporção do vídeo. O resultado fica em
`.runtime/camera-calibration.json`, carregado automaticamente pela estação. As
imagens não são necessárias nas próximas inicializações. O comando preserva um
arquivo já existente; `--force` recalcula. Reinicie a estação após mudar a calibração.

Para usar outro arquivo, configure `STATION_CAMERA_CALIBRATION`. O JSON contém
`camera_matrix` (matriz 3 × 3), `dist_coeffs` (coeficientes de distorção) e
`image_size` (`[largura, altura]`) da calibração. A estação ajusta a matriz ao
tamanho do vídeo e mantém as caixas alinhadas à imagem original, mesmo quando
corrige a distorção internamente.

Sem esse arquivo, o detector usa intrínsecos aproximados configuráveis em
`STATION_CAMERA_PARAMS=600,600,320,240` e `STATION_CAMERA_SIZE=640,480`. A dashboard
marca a distância com **(est.)**. **O lado preto real da tag também precisa ser
medido** e configurado em `STATION_TAG_SIZE_M`, em metros. O padrão de **0,05 m**
vem do código recebido e permanece provisório; uma câmera calibrada não corrige
uma escala errada do tamanho da tag. Não use essa leitura provisória como medida
confirmada de chegada física.

O GET de `/api/rover/vision` inclui `automatic:true` e o estado de cada detector.
`apriltag` contém motivo, família, tamanho configurado, indicação de calibração e
resultado visual. Os POST antigos com `enabled:true` permanecem como confirmação
sem efeito quando a fase permite; `enabled:false` retorna HTTP 409, pois não há
desligamento manual dos detectores. A visualização é controlada localmente no
navegador e não envia POST à estação. Quadros/resultados antigos são descartados
nas trocas de fase ou conexão.

## Identificação e publicação na estação base

`apps/rover/roboticrover_pi3/station_vision.py` executa YOLO sobre o WHEP da Pi. É iniciado por `inicia_comunicacao.py` nos modos local e competição. A identificação liga automaticamente no manual autorizado e carrega o modelo sem depender do primeiro quadro da câmera. O alternador **Caixas das peças** permite somente mostrar/ocultar as marcações e fica no canto inferior esquerdo do vídeo do Rover; a câmera da arena permanece independente.

O dropdown seleciona a peça desejada para a próxima busca. Três quadros consistentes confirmam o artefato e habilitam a publicação. O cartão **Estado atual** mostra o objeto em verde como **Desejada** ou em vermelho como **Indesejável**. A última peça confirmada fica salva em disco e outra classe reconhecida substitui esse resultado, habilitando nova publicação. O botão publica uma cópia da identificação salva; sair do manual sem publicar solicita o envio automaticamente quando houver identificação válida. Mensagens anteriormente solicitadas preservam seus dados.

No modo competição, a estação publica `rover/<id>/detection` com QoS 1 e sem retain, preservando solicitações pendentes em disco. No modo local, registra sem enviar ao professor. A busca e a aproximação `tag25h9` rodam na estação: selecionam a mais próxima não visitada, enviam PWM limitado à Pi e liberam o manual após confirmar a chegada. Os limites estão em [Navegação AprilTag](../docs/NAVEGACAO_APRILTAG.md). Os scripts de bancada abaixo permanecem separados desse fluxo.

Dependências, classes, tópico de chegada e roteiro manual estão em [INICIA_COMUNICACAO.md](../docs/INICIA_COMUNICACAO.md#missão-identificação-manual-e-publicação).

## Protótipo legado `vision/seguidor_apriltag_pi3.py`

Este script não é usado pelo iniciador. Ele abre câmera/serial diretamente e emite texto `esq,dir`, incompatível com o firmware integrado RR2. O fluxo atual usa `station_navigation.py` e `navigation.py` na estação, com `rover_navigation.py` na Pi. Não execute este protótipo junto da aplicação. Os valores abaixo pertencem ao protótipo, não ao seguidor integrado.

Implementa o controlador proporcional de aproximação e a cinemática inversa diferencial validados em simulação, integrados com a máquina de estados do Rover (`APROXIMACAO` → `AGUARDANDO_PEGA` via `approach_completed()`).

### Parâmetros físicos e de controle validados

| Parâmetro | Constante | Valor | Descrição |
| --- | --- | --- | --- |
| Raio efetivo da roda | `R_RODA` | `0.026 m` | Raio efetivo do pneu com deformação (`52 mm / 2`) |
| Bitola do chassi | `BITOLA` | `0.170 m` | Distância entre os centros das rodas (`17 cm`) |
| Distância de parada | `DIST_ALVO` | `0.15 m` | Distância segura de parada antes do alvo (`15 cm`) |
| Lado da AprilTag | `TAMANHO_TAG_M` | `0.05 m` | Tamanho real do lado preto da tag (`5 cm`) |
| Ganho linear / angular | `KP_LIN` / `KP_ANG` | `0.85` / `2.40` | Ganhos do controlador proporcional |
| Limites de velocidade | `V_MAX` / `OMEGA_MAX` | `0.24 m/s` / `1.80 rad/s` | Saturação linear e angular do chassi |
| Zona morta de PWM | `PWM_MINIMO` | `38` | PWM mínimo para vencer o atrito estático na ponte H L298N |
| Timeout de perda da tag | `TIMEOUT_TAG` | `0.40 s` | Tempo máximo sem detecção antes de frear (`0,0\n`) |

### Integração com a máquina de estados e `shared/contracts/`

- O seguidor (`SeguidorAprilTag`) só emite PWM diferente de zero quando o controlador do Rover está no estado `APROXIMACAO` com `station/heartbeat` válido e sem falha ativa (`faulted == False`).
- Ao atingir `DIST_ALVO = 0.15 m` alinhado (`erro_dist <= 0.015 m` e `|erro_ang| < 0.08 rad`), o seguidor zera os motores (`0,0\n`) e aciona `controller.approach_completed()`, realizando a transição para `AGUARDANDO_PEGA` com `manual_enabled: true` e `control_target: "manipulator"`.
- Se a tag sair do campo de visão por mais de `400 ms` (`TIMEOUT_TAG`), o watchdog visual força parada imediata (`0,0\n`).

### O que verificam os 7 testes (`tests/test_vision_apriltag.py`)

Para rodar somente esses testes no terminal: `.\.venv\Scripts\python.exe -m pytest tests/test_vision_apriltag.py -v` (Windows) ou `.venv/bin/python -m pytest tests/test_vision_apriltag.py -v` (Mac/Linux).

1. `test_medidas_do_chassi`: confere se o raio da roda (`0.026 m`), bitola (`0.170 m`), distância de parada (`0.15 m`) e timeout (`0.40 s`) estão com os valores corretos.
2. `test_pwm_zona_morta_e_limites`: verifica se velocidades muito baixas viram `0`, se valores médios respeitam o mínimo para vencer o atrito (`PWM_MINIMO`) e se não passa de `-255` a `255`.
3. `test_cinematica_reta_e_giro`: garante que andar em linha reta manda a mesma velocidade para as duas rodas e que girar no próprio eixo manda velocidades opostas.
4. `test_controle_para_a_15_cm_e_corrige_lado`: checa se o robô para ao chegar a `15 cm`, acelera quando está longe, gira para o lado certo quando a tag está deslocada e formata `"esq,dir\n"`.
5. `test_seguidor_com_controller_do_rover`: testa as travas no `Controller` principal — só anda em `APROXIMACAO`, freia se perder a tag por mais de `0.40 s` e muda para `AGUARDANDO_PEGA` ao chegar.
6. `test_seguidor_com_controller_da_pi3`: faz a mesma checagem de aproximação e transição para `AGUARDANDO_PEGA` usando o `SimulatedController` da Raspberry Pi 3.
7. `test_firmware_tem_watchdog_e_nao_usa_pinos_18_19`: lê os arquivos `.ino` do Arduino Mega para garantir que o watchdog de `350 ms` está presente e os pinos `18` e `19` seguem livres para a ArbotiX-M.
