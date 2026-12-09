"""Configure the Pi 3's native shutdown button; changes take effect after a reboot."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

BEGIN = '# BEGIN ROBOTICROVER POWER BUTTON'
END = '# END ROBOTICROVER POWER BUTTON'
LOGIND = Path('/etc/systemd/logind.conf.d/80-roboticrover-power-button.conf')
LOGIND_CONTENT = (
    '# Managed by RoboticRover install_power_button.py\n'
    '[Login]\n'
    'HandlePowerKey=poweroff\n'
    'HandlePowerKeyLongPress=ignore\n'
)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def without_managed_block(text):
    if text.count(BEGIN) != text.count(END) or text.count(BEGIN) > 1:
        raise ValueError('O bloco existente do botão está incompleto ou duplicado; preserve e confira o config.txt')
    clean = re.sub(r'(?m)^' + re.escape(BEGIN) + r'\n[\s\S]*?^' + re.escape(END) + r'\n?', '', text)
    if BEGIN in clean or END in clean:
        raise ValueError('Os marcadores existentes do botão não estão na ordem esperada; confira o config.txt')
    return clean


def inspect_includes(path, content=None, seen=None):
    """Read includes too, refusing conflicting overlays rather than replacing them."""
    seen = set() if seen is None else seen
    path = path.resolve()
    if path in seen:
        return []
    seen.add(path)
    text = path.read_text() if content is None else content
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        location = f'{path}:{number}'
        lines.append((location, line))
        if line.startswith('include '):
            included = path.parent / line.split(None, 1)[1].strip()
            if not included.is_file():
                raise ValueError('Não foi possível conferir o arquivo de boot incluído: ' + str(included))
            lines.extend(inspect_includes(included, seen=seen))
    return lines


def configuration(args):
    boot = args.boot_config or next((path for path in (
        Path('/boot/firmware/config.txt'), Path('/boot/config.txt')) if path.is_file()),
        Path('/boot/firmware/config.txt'))
    if boot.is_symlink():
        raise ValueError('Escolha o arquivo real com --boot-config; o destino é um link simbólico')
    original = boot.read_text() if boot.exists() else ''
    clean = without_managed_block(original)
    lines = inspect_includes(boot, clean)
    for location, line in lines:
        if re.match(r'dtoverlay\s*=\s*gpio-(?:shutdown|poweroff)\s*(?:,|$)', line):
            raise ValueError('Já existe um overlay de energia fora do bloco gerenciado: ' + location)
        if args.gpio == 3 and re.match(r'dtparam\s*=.*\bi2c(?:_arm)?=(?:on|true|1)(?:,|$)', line):
            raise ValueError('GPIO3 também é SCL do I2C; confira o uso do barramento em ' + location)
    if args.gpio == 3 and args.active_level == 'high':
        raise ValueError('Religamento pelo GPIO3 exige pulso baixo; não use um módulo ativo em nível alto nesse pino')
    if args.apply and args.active_level is None:
        raise ValueError('Informe --active-level low ou high após conferir a saída do módulo')
    active_low = args.active_level != 'high'
    overlay = (f'dtoverlay=gpio-shutdown,gpio_pin={args.gpio},active_low={int(active_low)},'
               f'gpio_pull={"up" if active_low else "down"},debounce=200')
    block = f'{BEGIN}\n[all]\n{overlay}\n{END}\n'
    updated = clean.rstrip('\n') + '\n\n' + block
    return boot, updated, {
        'boot_config': str(boot), 'gpio_bcm': args.gpio,
        'physical_signal_pin': 5 if args.gpio == 3 else 11,
        'active_level': args.active_level or 'NÃO CONFIRMADO; informe antes de aplicar',
        'wake_after_shutdown': args.gpio == 3 and args.active_level == 'low',
        'overlay': overlay if args.active_level else None,
        'logind_config': str(LOGIND), 'reboot_required': True,
        'reboot_or_shutdown_executed': False,
    }


def atomic_write(path, content, mode):
    if path.is_symlink() or path.exists() and not path.is_file():
        raise ValueError('Destino não é um arquivo regular: ' + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.rr-power-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply_configuration(args, boot, updated, plan):
    model = Path('/proc/device-tree/model')
    if not model.is_file() or 'Raspberry Pi 3' not in model.read_text():
        raise ValueError('A instalação deve ser executada na Raspberry Pi 3')
    if not boot.is_file() or not (boot.parent / 'overlays/gpio-shutdown.dtbo').is_file():
        raise ValueError('Configuração de boot ou overlay gpio-shutdown não encontrado')
    if not shutil.which('systemctl'):
        raise ValueError('Esta instalação requer systemd-logind')
    subprocess.run(['systemctl', 'is-active', '--quiet', 'systemd-logind'], check=True)
    if LOGIND.exists() and LOGIND.read_text() != LOGIND_CONTENT:
        raise ValueError('Já existe uma configuração diferente em ' + str(LOGIND) + '; preserve e confira antes de substituir')
    targets = {boot: updated.encode(), LOGIND: LOGIND_CONTENT.encode()}
    if all(path.is_file() and path.read_bytes() == content for path, content in targets.items()):
        print(json.dumps(dict(plan, installed=True, changed=False), ensure_ascii=False, indent=2))
        return
    backup = Path(tempfile.mkdtemp(prefix=time.strftime('%Y%m%d-%H%M%S') + '-',
                                  dir=make_backup_directory()))
    record = {'files': []}
    for index, (path, content) in enumerate(targets.items()):
        if path.is_symlink() or path.exists() and not path.is_file():
            raise ValueError('Destino não é um arquivo regular: ' + str(path))
        existed = path.exists()
        before = path.read_bytes() if existed else b''
        saved = backup / str(index)
        saved.write_bytes(before)
        record['files'].append({'path': str(path), 'backup': saved.name, 'exists': existed,
                                'mode': path.stat().st_mode & 0o777 if existed else 0o644,
                                'installed_sha256': digest(content)})
    (backup / 'backup.json').write_text(json.dumps(record, indent=2) + '\n')
    written = []
    try:
        for saved in record['files']:
            path = Path(saved['path'])
            atomic_write(path, targets[path], saved['mode'])
            written.append(saved)
        os.sync()
    except BaseException:
        for saved in reversed(written):
            restore_file(backup, saved)
        os.sync()
        raise
    print(json.dumps(dict(plan, installed=True, changed=True, backup=str(backup)), ensure_ascii=False, indent=2))
    print('Configuração salva. Reinicie manualmente somente após conferir a ligação e a polaridade do botão.')


def make_backup_directory():
    directory = Path('/var/backups/roboticrover-power')
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    return str(directory)


def restore_file(backup, saved):
    path = Path(saved['path'])
    if saved['exists']:
        atomic_write(path, (backup / saved['backup']).read_bytes(), saved['mode'])
    else:
        path.unlink(missing_ok=True)


def restore(backup):
    record = json.loads((backup / 'backup.json').read_text())
    for saved in record['files']:
        path = Path(saved['path'])
        if path.is_symlink() or not path.is_file() or digest(path.read_bytes()) != saved['installed_sha256']:
            raise ValueError('O arquivo mudou após a instalação; preserve as alterações e confira manualmente: ' + str(path))
    for saved in record['files']:
        restore_file(backup, saved)
    os.sync()
    print('Configuração anterior restaurada; a mudança vale após reiniciar manualmente.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--apply', action='store_true', help='Salvar configuração; não reinicia nem desliga')
    action.add_argument('--restore', type=Path, help='Restaurar backup se os arquivos não foram alterados depois')
    parser.add_argument('--gpio', type=int, choices=(3, 17), default=17, help='BCM17=pino físico 11; BCM3=pino físico 5')
    parser.add_argument('--active-level', choices=('low', 'high'), help='Nível elétrico da saída quando pressionado')
    parser.add_argument('--boot-config', type=Path, help='Arquivo de boot; padrão /boot/firmware/config.txt')
    args = parser.parse_args()
    if not args.apply and not args.restore:
        _, _, plan = configuration(args)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    if os.geteuid() != 0:
        parser.error('Use sudo na Pi para instalar ou restaurar a configuração de desligamento')
    with Path('/run/lock/roboticrover-power.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.restore:
            restore(args.restore.resolve())
        else:
            boot, updated, plan = configuration(args)
            apply_configuration(args, boot, updated, plan)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit('Botão não configurado: ' + str(exc))
