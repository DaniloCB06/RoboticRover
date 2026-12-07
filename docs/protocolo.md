# Protocolo v1 e estados

Cada mensagem possui `version`, `timestamp`, `source`, `simulated`, `type` e
`data`. Campos extras são rejeitados. O schema é validado em todas as entradas e
saídas Python; o Node-RED interpreta JSON e verifica envelope/tópico antes de
encaminhar aos Debug. A decisão final de comando pertence ao controlador Python.

## Máquina de estados

| Estado atual | Próximo modo permitido, além de espera e do próprio estado |
| --- | --- |
| SEGURO_ESPERA | BUSCA |
| BUSCA | APROXIMACAO |
| APROXIMACAO | AGUARDANDO_PEGA |
| AGUARDANDO_PEGA | CAPTURA_MANUAL |
| CAPTURA_MANUAL | BUSCA |

Os Injects simulam o progresso operacional. Não há detecção de objeto real nem
transições temporizadas que retomem uma missão sem intervenção. Todo modo emite
estado e log. Ações manuais de movimento só são aceitas em CAPTURA_MANUAL e
param em até 1 s pelo relógio monotônico local; ao expirar, entram em espera.
Qualquer mudança de modo também zera movimento e seu prazo.

A autorização manual pertence ao controlador e é publicada em
`rover/estado.data.manual_enabled`. A conclusão confirmada da aproximação,
representada por `AGUARDANDO_PEGA`, libera o operador e seleciona o manipulador.
O método `approach_completed()` permite à futura navegação informar essa
conclusão; não existe temporizador que simule chegada física. Início, BUSCA,
APROXIMAÇÃO, falhas, perda de heartbeat e reconexões não autorizam controle.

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

## Missão manual e eventos preparados para a navegação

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
| `rover/cmd/navigation` | Eventos locais preparados: `target`, `arrived`, `reset_visits`; nenhuma ação de tração |
| `rover/<id>/cmd/rr/navigation` | Mesmo evento encaminhado pela ponte da estação ao cliente da Pi |
| `rover/estado` / `rover/<id>/rr/estado` | Estado confirmado com `navigation_session`, `target_tag` e `visited_tags` |
| `rover/cmd/ack` / `rover/<id>/rr/cmd/ack` | Aceitação/rejeição do evento, com `navigation: true` |

O evento de missão usa envelope v1, `type: navigation_command`, origem configurada
por `NAVIGATION_SOURCE` (padrão `station-navigation`) e dados com `command_id`
UUID, `search_id`, `action`, `duration_ms: 300` e `expires_at` de 5 s.
O campo de duração é reservado; os eventos não comandam tração.
`target` e `arrived` também exigem `tag` inteiro. O receptor rejeita retained,
origem inesperada, prazo vencido e timestamp fora da janela comum do protocolo. O `search_id` é o valor de
`navigation_session` publicado pela Pi ao aceitar BUSCA. `reset_visits` só é
aceito em ESPERA; os outros eventos exigem a sessão correta.

`target` guarda uma tag ainda não visitada e muda BUSCA para APROXIMACAO, sem
mover rodas. O futuro navegador confirma a chegada por `arrived` ou chamando
`complete_approach(tag, search_id)` sob o lock do cliente da Pi. A confirmação
verifica o alvo, o estado e o heartbeat, pede parada, grava a lista persistente e
entra diretamente em CAPTURA_MANUAL. Repetições QoS 1 da mesma chegada não criam
outra visita/sessão. A lista fica em `.runtime/visited-tags.json` na Pi.
A família da integração futura é `tag25h9`; detecção da tag, escolha da mais
próxima e movimentação de aproximação não foram implementadas nesta entrega.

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
