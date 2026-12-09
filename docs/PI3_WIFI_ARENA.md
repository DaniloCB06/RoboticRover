# Wi-Fi automático da Raspberry Pi 3

A política usa os perfis já salvos no NetworkManager. A `ARENA-5G` também oferece
2,4 GHz, compatível com a Pi 3 Model B, apesar do nome. Não muda senhas, Ethernet,
SSH nem o ambiente gráfico, e não inicia o Rover ou os motores.

## Comportamento automático

- No boot: `ARENA-5G` tem prioridade 999; `LabIoT`, prioridade 100.
- Se as duas estiverem disponíveis, prefere a arena. Se a Pi estiver na LabIoT,
  a rotina identifica a arena quando ela aparecer e solicita a troca.
- Sem arena, usa LabIoT. Sem nenhuma das duas, aguarda e tenta novamente.
- O timer verifica a rede 20 segundos após cada execução. Não faz varreduras nem
  reconexões enquanto já está conectado à arena no modo automático.
- Falhas de conexão à arena mantêm/tentam LabIoT e limitam novas tentativas
  explícitas à arena a uma a cada 120 segundos. O NetworkManager também mantém
  sua própria reconexão automática, sem depender de uma sessão SSH.
- Outros perfis Wi-Fi têm autoconexão desabilitada, mas permanecem salvos.
- A instalação configura economia de energia desligada nos perfis Arena e LabIoT
  para as próximas conexões. A rotina abaixo também ajusta a conexão ativa.

Os arquivos ficam em `infra/network/`. O serviço `rover-arena-wifi.service` chama
o helper instalado em `/usr/local/libexec/roboticrover/arena_wifi.py`. O timer
`rover-arena-wifi.timer` inicia no boot. A configuração em
`/etc/roboticrover/arena-wifi.json` guarda apenas nomes/UUIDs e interface;
credenciais continuam no NetworkManager.

## Instalar uma vez na Pi

Com os dois perfis já salvos, confira o plano, sem alterar a rede:

```bash
cd /home/puc/RoboticRover
python3 infra/network/install_arena_wifi.py --operator puc
```

A instalação exige `sudo` porque escreve unidades do sistema, configura os
perfis e instala uma permissão restrita para os comandos de rede:

```bash
sudo /usr/bin/python3 infra/network/install_arena_wifi.py --apply --operator puc
```

Ela cria backup em `/var/backups/roboticrover-network/`, incluindo os parâmetros
alterados e cópias protegidas dos perfis. Instala a política e habilita o timer.
Não pede nem imprime senhas de Wi-Fi. Perfis dependentes de um chaveiro gráfico
são recusados, pois não servem para uma inicialização sem desktop. Para vários
perfis com o mesmo SSID, especifique `--arena-profile UUID`/`--lab-profile UUID`.

`--prepare-only` instala os arquivos e os comandos manuais, mas não ativa o timer
nem modifica as preferências dos perfis. Depois use `--apply` para ativar a política.
Uma falha na aplicação tenta restaurar o backup e a conexão anterior.

A seleção automática pode mudar o IP e encerrar a sessão SSH ao conectar à arena.
Nesse caso, conecte o Mac à mesma rede e reconecte a `puc.local`.

## Escolher pelo iniciador no Mac

O menu de `inicia_comunicacao.py` tem duas opções exclusivas de rede:

```bash
.venv/bin/python inicia_comunicacao.py --mode 3  # somente LabIoT na Pi
.venv/bin/python inicia_comunicacao.py --mode 4  # somente ARENA-5G na Pi
```

Essas opções autenticam por SSH e terminam após solicitar/conferir a rede. Não
iniciam MQTT, vídeo, YOLO ou o cliente do Rover e não exigem acesso ao professor.
Encerre uma execução ativa do iniciador antes de usá-las. O Mac continua na rede
que o operador escolheu; apenas o Wi-Fi da Pi é alterado.

A escolha manual ignora a outra rede até reiniciar a Pi ou voltar ao automático.
Se a rede escolhida não estiver ao alcance, a conexão atual é preservada e o
comando informa a falha. Se a troca cortar o SSH, o iniciador distingue a
solicitação aceita de uma conexão efetivamente confirmada. A Pi continua a
operação de rede mesmo que o canal SSH feche.

Para voltar ao automático sem reiniciar, execute na Pi:

```bash
sudo -n /usr/bin/python3 -I /usr/local/libexec/roboticrover/arena_wifi.py --select auto
```

`/etc/sudoers.d/roboticrover-wifi` autoriza `puc` sem senha apenas para esse helper
com `--select lab`, `--select arena` ou `--select auto`. Não concede execução
genérica de Python ou outros comandos como root. O helper/configuração instalados
são de root. A permissão permite ao menu funcionar sem depender do desktop.

## Estabilidade do Wi-Fi

Para uma Pi já configurada, desligue a economia de energia sem trocar o SSID,
reiniciar NetworkManager, reiniciar a Pi ou desfazer a seleção manual:

```bash
sudo /usr/bin/python3 /home/puc/RoboticRover/infra/network/install_arena_wifi.py --stabilize-wifi
```

Esse comando exige autenticação sudo no terminal. Ele salva um backup protegido,
configura `802-11-wireless.powersave=2` nos dois perfis e executa
`iw dev wlan0 set power_save off` para ajustar o driver na conexão atual. O
NetworkManager define o valor 2 como [economia de energia desabilitada](https://networkmanager.dev/docs/api/latest/settings-802-11-wireless.html).
As senhas e a política de prioridade/fallback permanecem preservadas. Em caso
de falha, o comando tenta restaurar os valores anteriores sem reconectar.

Para conferir, sem alterar a rede:

```bash
/usr/sbin/iw dev wlan0 get power_save
/usr/sbin/iw dev wlan0 link
nmcli -g 802-11-wireless.powersave connection show LabIoT
nmcli -g 802-11-wireless.powersave connection show ARENA-5G
```

O driver deve informar `Power save: off`; os perfis devem informar `disable`
ou o valor 2. Isso remove a economia de energia como possível fonte de pausas,
mas não corrige sinal insuficiente, interferência ou falhas do ponto de acesso.

## Consultar e restaurar

```bash
systemctl status rover-arena-wifi.timer
sudo journalctl -u rover-arena-wifi.service -n 40 --no-pager
nmcli -t -f DEVICE,STATE,CONNECTION device
cat /run/roboticrover/wifi-last-request.json
```

A escolha manual fica em `/run/roboticrover/wifi-override.json` e desaparece no
reboot. O serviço preserva esse diretório entre suas execuções. Para restaurar um
backup, use o caminho exibido pelo instalador:

```bash
sudo /usr/bin/python3 infra/network/install_arena_wifi.py --restore /var/backups/roboticrover-network/IDENTIFICADOR
```

Isso restaura os parâmetros dos perfis e arquivos anteriores, sem apagar perfis
novos. As cópias de keyfiles ficam protegidas no backup para recuperação manual.
Esta configuração não remove o desktop. A mudança para boot em console pode ser
feita depois, mantendo NetworkManager, SSH e o timer habilitados.
