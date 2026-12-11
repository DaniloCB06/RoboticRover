# Protocolo v1 e estados

Cada mensagem possui `version`, `timestamp`, `source`, `simulated`, `type` e
`data`. O cliente operacional `roboticrover_pi3` valida envelope, tópicos,
origem e prazos em `protocol.py`; a autorização final pertence à FSM na Pi.
O pacote legado `rover` usa o JSON Schema do simulador. A extensão de
`navigation_command` também está documentada nesse schema.

## Máquina de estados operacional

| Estado atual | Transição |
| --- | --- |
| SEGURO_ESPERA | BUSCA por comando do operador |
| BUSCA | APROXIMACAO ao confirmar a tag não visitada mais próxima visível |
| APROXIMACAO | CAPTURA_MANUAL após confirmar chegada e parada |
| CAPTURA_MANUAL | BUSCA para novo ciclo, ou ESPERA |

ESPERA/PARAR são aceitos em qualquer estado. O modo APROXIMACAO não pode ser
forçado pelo botão de modo: exige o alvo validado da navegação. O estado
AGUARDANDO_PEGA permanece disponível para compatibilidade, mas o seguidor
integrado passa diretamente para CAPTURA_MANUAL. Ações manuais de movimento
só são aceitas em CAPTURA_MANUAL. Os comandos de tração têm prazo curto no
adaptador serial e watchdog independente no Mega.

A autorização manual pertence ao controlador e é publicada em
`rover/estado.data.manual_enabled`. `approach_completed(enter_manual=True)`
libera o operador e seleciona o manipulador após a confirmação da chegada.
BUSCA/APROXIMACAO, falhas, perda de heartbeat e reconexões não autorizam
controle manual por si só. A confirmação de chegada depende de quadros e
distância medidos, não apenas de tempo transcorrido.

Espaço envia `PARAR` com `take_control: true`; o Rover sempre pode parar, mas
só autoriza controle se o heartbeat for válido e não houver falha latched.
Após confirmação, a dashboard solicita `CAPTURA_MANUAL` com
`operator_override: true`. A transição exige `SEGURO_ESPERA` e autorização
prévia: uma parada comum ou o modo ESPERA não cria permissão. O botão MANUAL
executa a mesma sequência de parada com tomada de controle e aguarda a autorização.
BUSCA revoga a autorização. Paradas e fim de pulsos durante uma sessão manual
válida preservam a autorização até retorno ao automático ou falha.

No cliente da Pi, PARAR sem `take_control` durante o manual interrompe o movimento
e preserva o estado manual. O pedido explícito de modo ESPERA encerra a fase e
revoga a autorização. Essa distinção evita publicar artefatos ao soltar uma tecla.

`rover/cmd/manual.data.target` identifica `rover` (padrão para clientes antigos)
ou `manipulator`. O Rover aceita `AVANCAR`, `RECUAR`, `ESQUERDA`, `DIREITA`,
`AVANCAR_ESQUERDA`, `AVANCAR_DIREITA`, `RECUAR_ESQUERDA` e `RECUAR_DIREITA`;
o manipulador aceita `SUBIR`, `DESCER`, `ESQUERDA`, `DIREITA`. Ambos aceitam
`PARAR`. Ações incompatíveis com o destino são rejeitadas. A troca de destino
envia uma parada com o novo `target` antes de liberar o próximo comando.
As laterais do Rover giram no próprio eixo. Com percentuais linear/angular iguais,
as diagonais seguem o sentido de avanço/ré e a roda interna recebe metade da referência da externa. Os
comandos diagonais são exclusivos de `target: "rover"`; o braço mantém os quatro
movimentos e não mostra diagonais na dashboard.

Os campos opcionais `linear_speed_pct` e `angular_speed_pct` aceitam inteiros de
0 a 100, com padrão 40 quando ausentes. São validados em HTTP/WS, no envelope
MQTT e na Pi, e acompanham estado/ACK do destino selecionado. Rover e braço têm
perfis separados na dashboard. O Rover aplica linear aos componentes de avanço/ré
e angular aos giros, combinando ambos nas diagonais. Uma referência final zero
solicita parada, sem rearmar as rodas. Para o braço, linear corresponde a
SUBIR/DESCER e angular a ESQUERDA/DIREITA; a atuação física ainda depende da
integração do manipulador. Não são medidas de velocidade em m/s ou rad/s.
O estado e o ACK incluem `control_target`; o simulador mantém `motion: PARAR`
ao controlar o braço e publica a ação separadamente em `arm_motion`. Os
clientes usam simulação por padrão. A ponte USB opt-in da Pi controla somente a
tração: [CONTROLE_MANUAL_MOTORES.md](CONTROLE_MANUAL_MOTORES.md). Não há cinemática,
captura/soltura ou atuação real do braço implementada.

A estação preserva o UUID opcional recebido da dashboard nos comandos HTTP/WS,
permitindo correlacionar cada etapa ao seu ACK. Mensagens sem UUID continuam
recebendo um UUID gerado pela estação. A interface depende do estado confirmado
e de `manual_enabled: true`; o ACK sozinho não libera botões. Durante o
automático, todos os botões do direcional e os atalhos manuais ficam bloqueados.
Espaço permanece disponível para tomada de controle. O primeiro movimento após
espera autorizada solicita o modo manual antes de enviar direção.

## Decisão e ACK

1. Limite de 16 KiB, UTF-8, JSON estrito (sem NaN, Infinity ou chaves repetidas).
2. Schema e tipo compatível com tópico; versão 1.0 e marca de simulação obrigatória.
3. UUID válido; `source` igual à origem configurada da estação.
4. Comando nunca retained. MQTT 5 e `retainAsPublished` preservam o flag inclusive
   para publicação retained recebida por uma assinatura que já estava ativa.
5. Timestamp com fuso: idade máxima 10 s, tolerância futura 2 s. `expires_at`
   deve ser posterior à emissão e ao recebimento e até 10 s após a emissão.
6. UUID repetido com corpo idêntico dentro da validade recebe o ACK original com
   `duplicate: true`, sem reexecutar. Corpo diferente com o mesmo UUID é rejeitado.
7. Exceto PARAR/SEGURO_ESPERA, exige broker conectado, heartbeat fresco e nenhuma
   falha latched. Em seguida aplica-se a tabela de transições ou a regra manual.

O ACK contém `accepted`, `reason`, `state` resultante da decisão original e
`duplicate`. Para duplicata, `state` pode ser histórico: não deve ser interpretado
como estado atual. Consulte `rover/estado`. JSON malformado ou UUID inválido recebe
ACK de rejeição com `command_id: null`, pois não há correlação confiável. Um
payload inválido com UUID válido preserva a correlação. Mensagens maiores que o
limite do broker podem ser descartadas antes de chegar ao cliente, sem ACK.

A deduplicação guarda até 512 decisões na memória do processo. Não promete
exactly-once através de reinícios ou após a remoção de um ID do cache. QoS 1
admite duplicatas; um futuro protocolo físico deverá tratar persistência e
confirmações do microcontrolador antes de garantir execução única.

## Disponibilidade

`rover/status` e `rover/estado` são retained como último conhecimento. Estado
retained não prova que o Rover está online. Telemetria, alarmes, logs e ACKs não
são retained, evitando reapresentar eventos antigos como novos.

`station/heartbeat` é um tópico adicional necessário para detectar a perda do
Node-RED enquanto o broker permanece ativo. O fluxo envia um pulso por segundo,
com origem esperada, timestamp fresco e UUID de sessão. Retained, origem incorreta
ou pulso velho não renovam o prazo. Sessão nova força espera. O relógio monotônico
mede o timeout local; o relógio UTC valida a idade das mensagens.

Após 4 s sem heartbeat, o controlador entra em espera e gera alarme. O laço do
simulador verifica isso a cada 50 ms (sujeito ao escalonamento do SO, sem garantia
de tempo real). Ao perder o broker, o callback põe o estado em espera, invalida o
heartbeat e zera movimento. A detecção TCP/keepalive não é instantânea; o prazo
de heartbeat continua oferecendo o limite local mesmo quando o TCP fica preso.

Reconexões usam sessão MQTT limpa para evitar fila de comandos antigos. O
controlador assina novamente os tópicos e publica estado seguro e status. O
broker de desenvolvimento não persiste mensagens. Callbacks e ciclo de sensores
são serializados por lock; o gerador artificial não conhece MQTT.

Os contratos desta fase não são uma barreira de autenticação: qualquer cliente
local autorizado ao broker anônimo pode declarar a origem da estação. Use ACL,
credenciais e TLS antes de conectar o Rover pela rede.

## Missão manual e navegação AprilTag

A estação confirma a peça em três quadros distintos, apenas no manual autorizado.
A identificação liga automaticamente ao entrar no manual, com carregamento do modelo
independente da chegada de quadros, e continua ativa mesmo com as caixas ocultas no player.
A seleção desejada é fixada no início da busca; a publicação usa a identificação
real e sua confiança, mesmo quando o objeto é indesejável. A última peça confirmada
é salva e outra classe reconhecida substitui o resultado, habilitando nova publicação.
Cada solicitação publica uma cópia independente; sair do manual sem usá-lo solicita
o envio da última identificação confirmada.
Não há publicação se nenhuma peça válida foi reconhecida.

| Tópico | Função |
| --- | --- |
| `rover/<id>/detection` | Publicação da estação: `ts`, `artifact`, `conf` e, se conhecido, `tag`; QoS 1, sem retain |
| `arena/state` | Rodada atual, usada para impedir envio de pendências de outra rodada |
| `rover/cmd/navigation` | Navegação local: `target`, `drive`, `stop`, `arrived`, `reset_visits` |
| `rover/<id>/cmd/rr/navigation` | Mesmo evento encaminhado pela ponte da estação ao cliente da Pi |
| `rover/estado` / `rover/<id>/rr/estado` | Estado confirmado com `navigation_session`, `target_tag` e `visited_tags` |
| `rover/cmd/ack` / `rover/<id>/rr/cmd/ack` | Aceitação/rejeição do evento, com `navigation: true` |

A navegação usa envelope v1, `type: navigation_command`, origem `NAVIGATION_SOURCE`
(padrão `station-navigation`), `command_id` UUID, `search_id`, `action`,
`duration_ms: 300` e `expires_at`. A Pi publica `navigation_session` ao aceitar
BUSCA; todas as ações, exceto `reset_visits`, exigem esse ciclo e `sequence`
inteiro crescente. `reset_visits` só é aceito em ESPERA.

| Ação | Campos específicos | Efeito / QoS |
| --- | --- | --- |
| `target` | `tag` | Para e trava o alvo não visitado; BUSCA → APROXIMACAO; QoS 1 |
| `drive` | `phase`, `tag` (nulo em BUSCA), `left_pwm`, `right_pwm`, `linear_pwm`, `angular_pwm`, `frame_id`, `observed_at` | PWM lógico das rodas; QoS 0 nas duas etapas da ponte |
| `stop` | Nenhum | Desarma a tração em BUSCA/APROXIMACAO; QoS 1 |
| `arrived` | `tag`, `distance_m`, `frame_id`, `observed_at` | Confirma chegada após parada; QoS 1 |
| `reset_visits` | Nenhum | Limpa a lista persistente em ESPERA; QoS 1 |

`drive` e `arrived` têm `expires_at` de 500 ms e exigem observação de até
750 ms. Os demais expiram em 2 s. `frame_id` deve crescer para cada comando
baseado em imagem: republicar o mesmo quadro não renova movimento. A lease da
tração é limitada a 300 ms, ao prazo do envelope e à idade do quadro. A busca
aceita apenas giro à esquerda; a aproximação exige a tag travada, fase correta,
heartbeat e PWM dentro do limite autônomo configurado na Pi. As polaridades
físicas são aplicadas pelo mesmo adaptador serial usado no manual.

A estação confirma o alvo em dois quadros e a chegada em pelo menos três,
mantendo distância estimada de até 18 cm por 300 ms (padrões). A Pi exige
200 ms parada, desarma o Mega e chama `complete_approach(tag, search_id)`.
Grava a tag em `.runtime/visited-tags.json` e entra diretamente em CAPTURA_MANUAL.
A chegada repetida não cria outra visita. Retained, replay, fonte inesperada,
fase/ciclo incorretos e referências vencidas não autorizam atuação.
Cada `drive` recebe um ACK de execução ou rejeição; a estação aguarda essa
confirmação antes de enviar a próxima referência, com limite de 10 Hz. Trazem `search_id`, `sequence`, `action`, `frame_id` e
`requested_pwm`. Referências/observações vencidas também geram rejeição visível;
a ponte da competição pode reportá-la com origem `competition-bridge`.

A estação mantém a última identificação (`last_detection`), solicitações e seleção
em `.runtime/vision-publications.json`. O resultado é salvo antes de qualquer
publicação, permanece entre etapas/reinícios e não é apagado ao ocultar as caixas.
Atualizar a última peça não modifica solicitações anteriores. O PUBACK só atualiza
o status da peça exibida quando corresponde à mesma identificação.
Depois de solicitado, o envio pode aguardar a reconexão; o timestamp é gerado na
publicação e o PUBACK é registrado separadamente da pontuação do juiz. Ao
reiniciar com resultado de envio desconhecido, a aplicação marca a pendência
como não confirmada e não a publica de novo automaticamente. No modo local,
a identificação é registrada sem publicação externa.


### Preparação do braço na BUSCA

Estado/status do Rover incluem `search_pose_status` (`idle`, `positioning`,
`ready`, `failed` ou `cancelled`), `search_pose_joint`, `search_pose_error` e
`search_pose_targets`. O ciclo BUSCA inicia com `positioning`: S1=132,6°,
S3=233,7°, S4=239,3°. A Pi rejeita `drive` e `target` com
`search_pose_not_ready` até concluir a sequência. A estação aguarda o estado
`ready` sem enviar STOP de navegação durante a preparação dos servos.
Uma parada de navegação recebida nessa etapa cancela a preparação e libera
manual com heartbeat válido; o timeout nunca inicia as rodas.


### Sliders autônomos e interrupção

`linear_pwm` e `angular_pwm` são seleções de 0 a 255; o par E/D não pode exceder
ambas. Em BUSCA, somente o giro à esquerda até `angular_pwm` é permitido. Na
aproximação, os valores definem avanço e correção angular. `MOTOR_PWM` limita a
saída física. Esses controles não alteram o perfil manual.

`navigation_error`, `arrival_confirmed` e `arrival_distance_m` aparecem nos
estados/status da Pi. Uma falha no automático vai a ESPERA, com acesso manual
se houver heartbeat, sem registrar chegada. CAPTURA_MANUAL automática só ocorre
em `complete_approach` com distância válida de até 18 cm por padrão. A Pi deve
anunciar `NAVIGATION_CONTROLS_REVISION >= 3` para o iniciador aceitar a instalação.
