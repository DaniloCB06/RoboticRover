"""Install arena-first Wi-Fi with LabIoT fallback; default mode only prints a plan."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
import uuid

from arena_wifi import CONFIG, LOCK, OVERRIDE, command, current_ssid, nm, value

SOURCE = Path(__file__).resolve().parent
FILES = {
    '/usr/local/libexec/roboticrover/arena_wifi.py': 'arena_wifi.py',
    '/etc/systemd/system/rover-arena-wifi.service': 'rover-arena-wifi.service',
    '/etc/systemd/system/rover-arena-wifi.timer': 'rover-arena-wifi.timer',
}
FIELDS = ('connection.autoconnect', 'connection.autoconnect-priority',
          'connection.autoconnect-retries', 'connection.permissions',
          'connection.interface-name', '802-11-wireless.band', '802-11-wireless.powersave')
TIMER = 'rover-arena-wifi.timer'
SUDOERS = Path('/etc/sudoers.d/roboticrover-wifi')


def announce(text):
    try:
        print(text, flush=True)
    except OSError:
        pass


def systemctl(*args, check=True):
    return command(['systemctl', *args], check=check)


def profiles():
    rows = nm('-t', '-f', 'UUID,TYPE', 'connection', 'show').stdout.splitlines()
    return [row.split(':', 1)[0] for row in rows if row.endswith(':802-11-wireless')]


def atomic_write(path, content, mode=0o644):
    if path.is_symlink():
        raise ValueError('Não será substituído um link simbólico: ' + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.rr-network-tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def restore(backup, *, reconnect=True):
    record = json.loads((backup / 'backup.json').read_text())
    systemctl('disable', '--now', TIMER, check=False)
    systemctl('stop', 'rover-arena-wifi.service', check=False)
    available = set(profiles())
    for profile, settings in record['profiles'].items():
        if profile in available:
            arguments = ['connection', 'modify', 'uuid', profile]
            for field, setting in settings.items():
                arguments.extend([field, setting])
            nm(*arguments)
    for name, saved in record['files'].items():
        path = Path(name)
        if saved['exists']:
            atomic_write(path, (backup / 'files' / name.lstrip('/')).read_bytes(), saved['mode'])
        else:
            path.unlink(missing_ok=True)
    systemctl('daemon-reload')
    if record['timer_enabled'] == 'enabled':
        systemctl('enable', TIMER)
    if record['timer_active'] == 'active':
        systemctl('start', TIMER)
    nm('device', 'set', record['interface'], 'autoconnect', 'yes')
    previous = record.get('active_uuid')
    if reconnect and previous and previous != '--' and previous in available:
        nm('connection', 'up', 'uuid', previous, 'ifname', record['interface'])
    announce('Configuração anterior restaurada. Backup: ' + str(backup))


def save_backup(wifi_profiles, interface):
    backup = Path('/var/backups/roboticrover-network') / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
    backup.mkdir(parents=True, mode=0o700)
    os.chmod(backup.parent, 0o700)
    record = {'profiles': {profile: {field: value(field, profile) for field in FIELDS}
                           for profile in wifi_profiles}, 'files': {}, 'interface': interface,
              'active_uuid': nm('-g', 'GENERAL.CON-UUID', 'device', 'show', interface).stdout.strip(),
              'timer_enabled': systemctl('is-enabled', TIMER, check=False).stdout.strip(),
              'timer_active': systemctl('is-active', TIMER, check=False).stdout.strip()}
    for name in [*FILES, str(CONFIG), str(SUDOERS), str(OVERRIDE)]:
        path = Path(name)
        if path.is_symlink() or path.exists() and not path.is_file():
            raise ValueError('Destino não é um arquivo regular: ' + name)
        record['files'][name] = {'exists': path.exists(), 'mode': path.stat().st_mode & 0o777 if path.exists() else 0o644}
        if path.exists():
            saved = backup / 'files' / name.lstrip('/')
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved)
    keyfiles = Path('/etc/NetworkManager/system-connections')
    if keyfiles.is_dir():
        # May contain passwords: never print/read their contents into the report.
        shutil.copytree(keyfiles, backup / 'networkmanager-keyfiles')
    (backup / 'backup.json').write_text(json.dumps(record, indent=2) + '\n')
    return backup


def select_profile(wifi_profiles, ssid, explicit=None, active=None):
    candidates = [profile for profile in wifi_profiles if value('802-11-wireless.ssid', profile) == ssid]
    if explicit:
        uuid.UUID(explicit)
        candidates = [profile for profile in candidates if profile == explicit]
    elif active in candidates:
        candidates = [active]
    if len(candidates) != 1:
        raise ValueError('É necessário escolher um único perfil salvo para ' + ssid)
    return candidates[0]


def stabilize_wifi(args):
    """Disable power saving without changing SSID, reconnecting or resetting a manual choice."""
    wifi_profiles = profiles()
    if nm('-g', 'GENERAL.TYPE', 'device', 'show', args.interface).stdout.strip() != 'wifi':
        raise ValueError('A interface selecionada não é Wi-Fi')
    active = nm('-g', 'GENERAL.CON-UUID', 'device', 'show', args.interface).stdout.strip()
    selected = [select_profile(wifi_profiles, args.arena_ssid, args.arena_profile, active),
                select_profile(wifi_profiles, args.lab_ssid, args.lab_profile, active)]
    if len(set(selected)) != 2:
        raise ValueError('Arena e fallback precisam ser redes diferentes')
    iw = shutil.which('iw')
    if not iw:
        raise ValueError('iw não está disponível para ajustar o Wi-Fi ativo sem reconectar')
    previous_runtime = command([iw, 'dev', args.interface, 'get', 'power_save']).stdout.strip().split(':')[-1].strip()
    if previous_runtime not in ('on', 'off'):
        raise ValueError('Não foi possível determinar a economia de energia atual do Wi-Fi')
    previous = {profile: value('802-11-wireless.powersave', profile) for profile in selected}
    backup = save_backup(wifi_profiles, args.interface)
    announce('Backup criado: ' + str(backup))
    try:
        for profile in selected:
            nm('connection', 'modify', 'uuid', profile, '802-11-wireless.powersave', '2')
        command([iw, 'dev', args.interface, 'set', 'power_save', 'off'])
        actual = command([iw, 'dev', args.interface, 'get', 'power_save']).stdout.strip()
        if actual.split(':')[-1].strip() != 'off':
            raise RuntimeError('O driver não confirmou a economia de energia desligada')
        report = {'wifi_power_save': 'off', 'interface': args.interface, 'backup': str(backup),
                  'profiles': {profile: value('802-11-wireless.powersave', profile) for profile in selected},
                  'current_ssid': current_ssid(args.interface), 'reconnected': False,
                  'manual_choice_preserved': True}
        (backup / 'stability-result.json').write_text(json.dumps(report, indent=2) + '\n')
        announce(json.dumps(report, ensure_ascii=False, indent=2))
    except BaseException:
        for profile, setting in previous.items():
            nm('connection', 'modify', 'uuid', profile, '802-11-wireless.powersave', setting, check=False)
        command([iw, 'dev', args.interface, 'set', 'power_save', previous_runtime], check=False)
        raise


def install(args):
    wifi_profiles = profiles()
    if nm('-g', 'GENERAL.TYPE', 'device', 'show', args.interface).stdout.strip() != 'wifi':
        raise ValueError('A interface selecionada não é Wi-Fi')
    active = nm('-g', 'GENERAL.CON-UUID', 'device', 'show', args.interface).stdout.strip()
    arena = select_profile(wifi_profiles, args.arena_ssid, args.arena_profile, active)
    lab = select_profile(wifi_profiles, args.lab_ssid, args.lab_profile, active)
    if arena == lab or args.arena_ssid == args.lab_ssid:
        raise ValueError('Arena e fallback precisam ser redes diferentes')
    config = {'interface': args.interface,
              'arena': {'ssid': args.arena_ssid, 'profile_uuid': arena},
              'lab': {'ssid': args.lab_ssid, 'profile_uuid': lab}}
    plan = dict(config, current_ssid=current_ssid(args.interface),
                other_wifi_profiles_to_disable=[item for item in wifi_profiles if item not in {arena, lab}],
                check_seconds=20, manual_choice='até reiniciar ou selecionar auto',
                wifi_power_save='off',
                operator=args.operator, desktop_changed=False, ethernet_changed=False, passwords_changed=False)
    if not args.apply and not args.prepare_only:
        announce(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    if not shutil.which('visudo'):
        raise ValueError('visudo não está disponível para validar a permissão dos comandos de rede')
    if systemctl('is-enabled', TIMER, check=False).stdout.strip() == 'masked':
        raise ValueError('O timer está mascarado; confira a configuração existente antes de instalar')
    for profile in (arena, lab):
        security_flags = value('802-11-wireless-security.psk-flags', profile)
        if security_flags and not re.match(r'^0(?:\s|$)', security_flags):
            raise ValueError('O perfil ' + value('connection.id', profile) + ' depende de um agente de senhas; salve a senha no NetworkManager do sistema para usar sem desktop')
    backup = save_backup(wifi_profiles, args.interface)
    announce('Backup criado: ' + str(backup))
    try:
        if systemctl('is-active', TIMER, check=False).stdout.strip() == 'active':
            systemctl('stop', TIMER)
        installed = Path('/usr/local/libexec/roboticrover')
        if installed.is_symlink():
            raise ValueError('O diretório de instalação não pode ser um link simbólico')
        installed.mkdir(parents=True, exist_ok=True)
        os.chown(installed, 0, 0)
        os.chmod(installed, 0o755)
        for name, source in FILES.items():
            atomic_write(Path(name), (SOURCE / source).read_bytes())
        atomic_write(CONFIG, (json.dumps(config, indent=2) + '\n').encode())
        helper = '/usr/bin/python3 -I /usr/local/libexec/roboticrover/arena_wifi.py --select '
        permission = args.operator + ' ALL=(root) NOPASSWD: ' + ', '.join(helper + mode for mode in ('lab', 'arena', 'auto')) + '\n'
        candidate = backup / 'sudoers-candidate'
        candidate.write_text(permission)
        command(['visudo', '-cf', str(candidate)])
        atomic_write(SUDOERS, permission.encode(), 0o440)
        systemctl('daemon-reload')
        if args.prepare_only:
            systemctl('disable', TIMER)
        else:
            for profile, priority in ((arena, '999'), (lab, '100')):
                nm('connection', 'modify', 'uuid', profile, 'connection.autoconnect', 'yes',
                   'connection.autoconnect-priority', priority, 'connection.autoconnect-retries', '0',
                   'connection.permissions', '', 'connection.interface-name', args.interface,
                   '802-11-wireless.band', 'bg', '802-11-wireless.powersave', '2')
            for other in wifi_profiles:
                if other not in {arena, lab}:
                    nm('connection', 'modify', 'uuid', other, 'connection.autoconnect', 'no')
            OVERRIDE.unlink(missing_ok=True)
            nm('device', 'set', args.interface, 'autoconnect', 'yes')
            systemctl('enable', '--now', TIMER)
        report = dict(plan, prepared=True, active=not args.prepare_only, backup=str(backup))
        (backup / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        announce(json.dumps(report, ensure_ascii=False, indent=2))
    except BaseException:
        restore(backup)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--apply', action='store_true', help='Ativar arena prioritária com fallback LabIoT')
    action.add_argument('--prepare-only', action='store_true', help='Instalar arquivos, sem mudar a rede nem ativar o timer')
    action.add_argument('--restore', type=Path, help='Restaurar um backup criado por este instalador')
    action.add_argument('--stabilize-wifi', action='store_true', help='Desligar economia de energia nos dois perfis e no Wi-Fi ativo, sem reconectar')
    parser.add_argument('--arena-ssid', default='ARENA-5G')
    parser.add_argument('--lab-ssid', default='LabIoT')
    parser.add_argument('--interface', default='wlan0')
    parser.add_argument('--arena-profile', help='UUID do perfil da arena, se houver duplicados')
    parser.add_argument('--lab-profile', help='UUID do perfil LabIoT, se houver duplicados')
    parser.add_argument('--operator', default=os.getenv('SUDO_USER', 'puc'), help='Usuário autorizado a escolher apenas lab/arena/auto')
    args = parser.parse_args()
    if (not re.fullmatch(r'[A-Za-z0-9_.:-]{1,15}', args.interface)
            or not re.fullmatch(r'[a-z_][a-z0-9_-]*', args.operator)
            or any(not 1 <= len(ssid.encode()) <= 32 or any(c in ssid for c in '\0\r\n') for ssid in (args.arena_ssid, args.lab_ssid))):
        parser.error('SSID ou interface inválidos')
    mutation = args.apply or args.prepare_only or args.restore or args.stabilize_wifi
    if mutation and os.geteuid() != 0:
        parser.error('Use sudo para instalar ou restaurar a configuração de rede')
    if not mutation:
        install(args)
        return
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    with LOCK.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.restore:
            restore(args.restore.resolve())
        elif args.stabilize_wifi:
            stabilize_wifi(args)
        else:
            install(args)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        announce('Configuração da arena não aplicada: ' + str(exc))
        raise SystemExit(1)
