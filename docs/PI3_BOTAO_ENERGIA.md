# Botão de desligamento da Raspberry Pi 3

O instalador em `infra/power/install_power_button.py` configura o overlay nativo
`gpio-shutdown` e o `systemd-logind`. O botão funciona a partir do boot,
independentemente da dashboard, SSH ou dos processos do Rover. O sistema faz o
desligamento normal, encerra processos e sincroniza o armazenamento.

A ligação escolhida pela equipe mantém **OUT no pino físico 11 / GPIO17**, para
**apenas shutdown**. A leitura por SSH confirmou `lo` com o botão solto, `hi`
com ele pressionado e retorno a `lo` ao soltar. Portanto, o módulo desta
montagem é **ativo em nível alto** (`--active-level high`). Repita essa
conferência se o módulo ou a ligação forem alterados.

A configuração foi instalada e carregada após reiniciar a Pi. O sistema
registrou o dispositivo `soc:shutdown_button@11`, monitorado pelo logind, e
confirmou `HandlePowerKey=poweroff`. No teste manual seguinte, o operador
pressionou e soltou o botão e confirmou a desconexão do SSH. O acompanhamento
do log foi interrompido com a conexão; não registrou as etapas finais do
shutdown. Aguarde a conclusão do desligamento antes de remover a alimentação.

## Ligação e religamento

Os números informados pela equipe são interpretados como **pinos físicos**:

| Conexão do módulo | Pino físico | Função |
| --- | --- | --- |
| VCC | 17 | Alimentação de 3,3 V |
| OUT atual | 11 | GPIO17 (numeração BCM) |
| GND | 14 | Terra |

**GPIO17 é o pino físico 11, e não o pino físico 17.** Com OUT nessa ligação,
é possível solicitar shutdown, mas não religar pelo mesmo GPIO.

Na Pi 3, o religamento após shutdown usa um pulso baixo no **GPIO3, pino físico
5**. Para as duas funções pelo mesmo botão, o circuito precisa manter esse
pino alto quando solto e levá-lo ao GND ao pressionar. O GPIO3 também é SCL
do I2C; não pode simultaneamente servir de botão e de clock para dispositivos.
[Referência oficial do overlay](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README#L1715-L1771).

Um botão simples momentâneo pode ligar diretamente os pinos físicos 5 e 14
(GPIO3 e GND), dispensando VCC. Para um módulo com VCC/OUT/GND, confirme o
modelo, a polaridade e o modo momentâneo antes de mudar OUT para o pino 5.
A saída deve ser compatível com lógica de 3,3 V. Um módulo ativo em nível alto
não oferece o comportamento de religamento esperado nessa ligação; o instalador
recusa essa combinação.

O shutdown para o sistema operacional; com o cabo conectado, a placa continua
alimentada. O botão não corta a alimentação. Esse estado permite o despertar
pelo GPIO3. Não foi configurado `gpio-poweroff`, que exige circuito externo e
interfere no despertar pelo GPIO3.
[Definição oficial no kernel da Raspberry Pi](https://github.com/raspberrypi/linux/blob/rpi-6.12.y/arch/arm/boot/dts/overlays/gpio-shutdown-overlay.dts).

## Preparar e instalar

Não aplique uma polaridade presumida: confirme se OUT fica baixo (`low`) ou
alto (`high`) quando o botão é pressionado. O instalador exige essa informação.

Com o gatilho ainda desativado, é possível consultar o sinal por SSH sem mudar
o pino. Execute uma vez com o botão solto e novamente com ele pressionado:

```bash
pinctrl get 17
```

`lo` indica nível baixo; `hi`, nível alto. Solto em `lo` e pressionado em `hi`
significa `--active-level high`; solto em `hi` e pressionado em `lo` significa
`--active-level low`. Confira também se soltar devolve o sinal ao nível inicial.
Se não houver mudança ou o estado permanecer travado, confira o módulo antes
de ativar o shutdown. Uma leitura em repouso, sozinha, não determina a polaridade.

Na Pi, confira o plano sem alterar a configuração. Para a ligação atual:

```bash
cd /home/puc/RoboticRover
python3 infra/power/install_power_button.py --gpio 17
```

Depois de confirmar a polaridade, informe `--active-level low` ou
`--active-level high` para visualizar o plano completo. Para instalar somente
o shutdown no pino físico 11, use a polaridade correspondente ao módulo:

```bash
sudo /usr/bin/python3 infra/power/install_power_button.py --apply --gpio 17 --active-level high
```

O comando corresponde ao módulo da equipe, confirmado como ativo em nível
alto. Para outro circuito, escolha `high` ou `low` conforme as duas leituras.

Em uma futura mudança de ligação, para desligamento e religamento, após adaptar
e conferir o circuito no GPIO3:

```bash
sudo /usr/bin/python3 infra/power/install_power_button.py --apply --gpio 3 --active-level low
```

A instalação salva backup em `/var/backups/roboticrover-power/`, adiciona um
bloco identificado em `/boot/firmware/config.txt` (ou `/boot/config.txt` em
sistemas antigos) e cria
`/etc/systemd/logind.conf.d/80-roboticrover-power-button.conf`. O logind recebe
`HandlePowerKey=poweroff`; o overlay filtra oscilações de contato por 200 ms.
Não são necessários pacotes Python, um daemon de polling ou uma conexão de rede.

O instalador não reinicia nem desliga a Pi e não altera o GPIO em execução.
Depois de conferir a ligação, reinicie manualmente para carregar a configuração:

```bash
sudo reboot
```

## Validação manual após instalar

1. Reconecte por SSH e confira `systemctl is-active systemd-logind`.
2. Toque e solte o botão. Aguarde o desligamento completo antes de retirar
   alimentação. Perder SSH, sozinho, não confirma que todas as gravações acabaram.
3. Mantendo a alimentação conectada, pressione novamente para religar, se o
   circuito estiver no GPIO3 e for compatível com o pulso baixo.

Os processos atuais do Rover, câmera e publicador já tratam SIGTERM para
encerramento. A estação base pode permanecer aberta aguardando a Pi retornar;
o operador precisa autorizar novamente os modos de operação após a recuperação.
O botão de shutdown não substitui a parada dos motores.

## Restauração

Use o caminho de backup exibido na instalação:

```bash
sudo /usr/bin/python3 infra/power/install_power_button.py --restore /var/backups/roboticrover-power/PASTA_DO_BACKUP
```

Se os arquivos foram editados depois, o instalador recusa sobrescrevê-los e
informa quais precisam de conferência manual. A restauração também exige
reinício manual para valer. Overlays de energia existentes fora do bloco
gerenciado são preservados e impedem a instalação automática até conferência.
