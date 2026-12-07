"""Arena-first Wi-Fi with LabIoT fallback and explicit per-boot selections."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import uuid

CONFIG = Path('/etc/roboticrover/arena-wifi.json')
LOCK = Path('/run/lock/roboticrover-arena-wifi.lock')
RUNTIME = Path('/run/roboticrover')
OVERRIDE = RUNTIME / 'wifi-override.json'
REPORT = RUNTIME / 'wifi-last-request.json'
ENV = dict(os.environ, LC_ALL='C', LANG='C')


def command(args, *, timeout=25, check=True):
    result = subprocess.run(args, capture_output=True, text=True, env=ENV, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Comando de rede recusado')
    return result


def nm(*args, check=True):
    return command(['nmcli', '--colors', 'no', '--wait', '15', *args], check=check)


def value(field, profile):
    return nm('-g', field, 'connection', 'show', 'uuid', profile).stdout.strip()


def current_uuid(interface):
    return nm('-g', 'GENERAL.CON-UUID', 'device', 'show', interface).stdout.strip()


def current_ssid(interface):
    active = current_uuid(interface)
    return value('802-11-wireless.ssid', active) if active and active != '--' else ''


def write_runtime(path, data):
    RUNTIME.mkdir(mode=0o755, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.write('\n')
    os.replace(temporary, path)


def emit(data):
    write_runtime(REPORT, dict(data, ts=int(time.time())))
    try:
        print(json.dumps(data, ensure_ascii=False), flush=True)
    except OSError:
        pass  # The network may have changed and closed this SSH channel.


def load_config():
    config = json.loads(CONFIG.read_text())
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,15}', config['interface']):
        raise ValueError('Interface inválida')
    for name in ('arena', 'lab'):
        network = config[name]
        if not 1 <= len(network['ssid'].encode()) <= 32 or any(char in network['ssid'] for char in '\0\n\r'):
            raise ValueError('SSID inválido')
        uuid.UUID(network['profile_uuid'])
        if value('802-11-wireless.ssid', network['profile_uuid']) != network['ssid']:
            raise ValueError('O perfil salvo não corresponde a ' + network['ssid'])
    return config


def visible_networks(interface):
    return set(nm('--escape', 'no', '-g', 'SSID', 'device', 'wifi', 'list',
                  'ifname', interface, '--rescan', 'yes').stdout.splitlines())


def mode_selection():
    if not OVERRIDE.exists():
        return 'auto'
    mode = json.loads(OVERRIDE.read_text()).get('mode')
    if mode not in {'auto', 'arena', 'lab'}:
        raise ValueError('Seleção de rede inválida')
    return mode


def connect(config, selected):
    network, interface = config[selected], config['interface']
    if current_ssid(interface) != network['ssid']:
        nm('connection', 'up', 'uuid', network['profile_uuid'], 'ifname', interface)
    if current_ssid(interface) != network['ssid']:
        raise RuntimeError('A conexão não foi confirmada em ' + network['ssid'])


def automatic_step(config):
    interface = config['interface']
    active = current_ssid(interface)
    # Native autoconnect handles boot/reconnect; scanning only preempts LabIoT.
    nm('device', 'set', interface, 'autoconnect', 'yes')
    if active == config['arena']['ssid']:
        return
    visible = visible_networks(interface)
    cooldown_path = RUNTIME / 'wifi-arena-retry.json'
    retry_at = json.loads(cooldown_path.read_text()).get('retry_at', 0) if cooldown_path.exists() else 0
    if config['arena']['ssid'] in visible and time.monotonic() >= retry_at:
        try:
            connect(config, 'arena')
            cooldown_path.unlink(missing_ok=True)
            print('Wi-Fi: conectado à rede prioritária da arena.', flush=True)
            return
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            write_runtime(cooldown_path, {'retry_at': time.monotonic() + 120})
            print('Wi-Fi: arena indisponível nesta tentativa; usando fallback. ' + str(exc), flush=True)
    active = current_ssid(interface)
    if active == config['lab']['ssid']:
        return
    if config['lab']['ssid'] in visible:
        connect(config, 'lab')
        print('Wi-Fi: conectado à LabIoT como fallback.', flush=True)
        return
    if active:
        nm('device', 'disconnect', interface)
        nm('device', 'set', interface, 'autoconnect', 'yes')
    print('Wi-Fi: nenhuma das duas redes está disponível; aguardando.', flush=True)


def select(config, selected):
    interface = config['interface']
    if selected == 'auto':
        OVERRIDE.unlink(missing_ok=True)
        emit({'accepted': True, 'selection': selected})
        automatic_step(config)
    else:
        network = config[selected]
        if current_ssid(interface) != network['ssid'] and network['ssid'] not in visible_networks(interface):
            raise ValueError(network['ssid'] + ' não está ao alcance; a conexão atual foi preservada')
        previous = mode_selection()
        previous_uuid = current_uuid(interface)
        emit({'accepted': True, 'selection': selected, 'ssid': network['ssid']})
        write_runtime(OVERRIDE, {'mode': selected})
        try:
            # Device-level autoconnect is runtime state; other SSIDs cannot preempt the choice.
            nm('device', 'set', interface, 'autoconnect', 'no')
            connect(config, selected)
            nm('device', 'set', interface, 'autoconnect', 'no')
        except (RuntimeError, subprocess.TimeoutExpired):
            write_runtime(OVERRIDE, {'mode': previous})
            nm('device', 'set', interface, 'autoconnect', 'yes' if previous == 'auto' else 'no', check=False)
            if previous_uuid and previous_uuid != '--':
                nm('connection', 'up', 'uuid', previous_uuid, 'ifname', interface, check=False)
            raise
    addresses = nm('-g', 'IP4.ADDRESS', 'device', 'show', interface).stdout.strip()
    actual = current_ssid(interface)
    emit({'connected': bool(actual), 'selection': selected, 'ssid': actual, 'address': addresses})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--select', choices=('lab', 'arena', 'auto'))
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise RuntimeError('Este serviço precisa de root para administrar o Wi-Fi')
    if args.select:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    config = load_config()
    with LOCK.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if args.select:
                raise RuntimeError('Uma operação de rede está em andamento; tente novamente em alguns segundos')
            return
        if nm('radio', 'wifi').stdout.strip() != 'enabled':
            nm('radio', 'wifi', 'on')
        if args.select:
            select(config, args.select)
            return
        mode = mode_selection()
        if mode == 'auto':
            automatic_step(config)
        else:
            nm('device', 'set', config['interface'], 'autoconnect', 'no')
            active = current_ssid(config['interface'])
            if active == config[mode]['ssid']:
                return
            if active:
                nm('device', 'disconnect', config['interface'])
                nm('device', 'set', config['interface'], 'autoconnect', 'no')
            if config[mode]['ssid'] in visible_networks(config['interface']):
                connect(config, mode)
                nm('device', 'set', config['interface'], 'autoconnect', 'no')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
        if os.geteuid() == 0:
            emit({'error': str(exc)})
        else:
            print(str(exc), flush=True)
        raise SystemExit(1)
