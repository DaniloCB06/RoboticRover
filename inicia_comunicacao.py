"""Inicia e encerra a comunicação do Mac e da Pi, sem Docker ou acesso à internet."""
from __future__ import annotations

import argparse
import errno
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv/bin/python"
RUNTIME = ROOT / ".runtime"
REMOTE_LEASE_SECONDS = 45

REMOTE_CLOCK = r'''
import json,sys,time
from pathlib import Path
boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
print('ready',flush=True)
for line in sys.stdin:
    if line.strip()=='ping':
        print(json.dumps({'epoch':time.time(),'monotonic':time.clock_gettime(time.CLOCK_MONOTONIC_RAW),'boot_id':boot}),flush=True)
'''

REMOTE_RUNNER = r'''
import fcntl, json, os, signal, subprocess, sys, threading, time
from pathlib import Path

data = json.loads(sys.stdin.readline())
os.chdir(data["directory"])
runtime = Path(".runtime")
runtime.mkdir(exist_ok=True)
lock = (runtime / "inicia_comunicacao.lock").open("a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
stopped = threading.Event()
stop_reason = ["solicitação da estação"]
output_lock = threading.Lock()
def emit(message):
    with output_lock:
        print(json.dumps(message), flush=True)
def stop_signal(signum, _frame):
    stop_reason[0] = "sinal " + str(signum)
    stopped.set()
for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(signum, stop_signal)
lease = [time.monotonic()]
lease_timeout = data.get("lease_timeout_s", 45)
def watch_parent():
    last_ack = 0
    try:
        for line in sys.stdin:
            if line.strip() == "stop":
                stopped.set()
                return
            if line.strip() == "keepalive":
                now = time.monotonic()
                gap = now - lease[0]
                lease[0] = now
                if now - last_ack >= 5 or gap >= 3:
                    emit({"keepalive": True, "gap_s": round(gap, 3)})
                    last_ack = now
        stop_reason[0] = "canal SSH da estação fechado"
    except OSError as exc:
        stop_reason[0] = "falha no canal SSH: " + str(exc)
    finally:
        stopped.set()
threading.Thread(target=watch_parent, daemon=True).start()
processes = []
logs = []
code = 0
try:
    for name, command in data["commands"]:
        log_path = runtime / (data["run_id"] + "-" + name + ".log")
        log = log_path.open("a")
        logs.append(log)
        process = subprocess.Popen(command, env=dict(os.environ, **data["environment"]),
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        processes.append((name, process))
    emit({"ready": True, "pids": {name: proc.pid for name, proc in processes},
          "logs": [str(Path(log.name).resolve()) for log in logs], "lease_timeout_s": lease_timeout})
    while not stopped.wait(.25):
        age = time.monotonic() - lease[0]
        if age > lease_timeout:
            stop_reason[0] = "estação não renovou a sessão por " + str(lease_timeout) + " segundos"
            emit({"error": "Estação não renovou a sessão; encerrando os serviços desta execução",
                  "last_keepalive_age_s": round(age, 3), "lease_timeout_s": lease_timeout})
            code = 1
            break
        for name, process in processes:
            if process.poll() is not None:
                stop_reason[0] = name + " encerrou"
                emit({"error": stop_reason[0], "code": process.returncode,
                      "log": str((runtime / (data["run_id"] + "-" + name + ".log")).resolve())})
                code = 1
                stopped.set()
                break
finally:
    for _, process in reversed(processes):
        if process.poll() is None:
            try: os.killpg(process.pid, signal.SIGINT)
            except ProcessLookupError: pass
    deadline = time.monotonic() + 10
    for _, process in reversed(processes):
        try: process.wait(timeout=max(.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            try: os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            process.wait()
    for log in logs: log.close()
    emit({"stopped": True, "reason": stop_reason[0]})
sys.exit(code)
'''

REMOTE_CHECK = r'''
import importlib.util, inspect, json, os, socket
from pathlib import Path
directory = Path(__import__("sys").argv[1])
os.chdir(directory)
required = ["roboticrover_pi3.camera", "roboticrover_pi3.competition_video", "aiortc", "av", "dotenv", "paho.mqtt"]
mission_events = importlib.util.find_spec("roboticrover_pi3.rover_navigation") is not None
missing = [module for module in required if importlib.util.find_spec(module) is None]
speed_controls = False
integrated_controls = False
if not missing:
    from roboticrover_pi3 import protocol
    from roboticrover_pi3.controller import SimulatedController
    from roboticrover_pi3.motors import SerialMotors
    speed_controls = (callable(getattr(protocol, "speed_percentages", None))
                      and hasattr(SimulatedController, "selected_speeds")
                      and all(key in inspect.signature(SerialMotors.move).parameters
                              for key in ("linear_speed_pct", "angular_speed_pct")))
    integrated_controls = callable(getattr(SerialMotors, 'servo', None)) and 'SERVO' in protocol.MANUAL_ACTIONS
running = []
for item in Path("/proc").iterdir():
    if not item.name.isdigit(): continue
    try: command = (item / "cmdline").read_bytes().split(b"\0")
    except OSError: continue
    if b"-m" in command:
        module = command[command.index(b"-m") + 1]
        if module in (b"roboticrover_pi3", b"roboticrover_pi3.competition_rover",
                      b"roboticrover_pi3.camera", b"roboticrover_pi3.competition_video", b"rover"):
            running.append({"pid": int(item.name), "module": module.decode()})
ports = []
for port, kind in ((8080, socket.SOCK_STREAM), (5002, socket.SOCK_DGRAM)):
    with socket.socket(socket.AF_INET, kind) as sock:
        try: sock.bind(("127.0.0.1", port))
        except OSError: ports.append(port)
camera = Path("/dev/v4l/by-id/usb-Generic_USB2.0_PC_CAMERA-video-index0").exists()
print(json.dumps({"connection": os.environ.get("SSH_CONNECTION", "").split(), "missing": missing,
                  "mission_events": mission_events,
                  "station_navigation": getattr(__import__('roboticrover_pi3.rover_navigation', fromlist=['STATION_NAVIGATION_SUPPORTED']), 'STATION_NAVIGATION_SUPPORTED', False) if mission_events else False,
                  "search_pose": getattr(__import__('roboticrover_pi3.rover_navigation', fromlist=['SEARCH_POSE_SUPPORTED']), 'SEARCH_POSE_SUPPORTED', False) if mission_events else False,
                  "navigation_controls_revision": getattr(__import__('roboticrover_pi3.rover_navigation', fromlist=['NAVIGATION_CONTROLS_REVISION']), 'NAVIGATION_CONTROLS_REVISION', 0) if mission_events else 0,
                  "speed_controls": speed_controls,
                  "integrated_controls": integrated_controls,
                  "station_clock": bool(getattr(__import__('roboticrover_pi3.station_clock',fromlist=['supports_raw_clock']),'supports_raw_clock',False)) if importlib.util.find_spec('roboticrover_pi3.station_clock') is not None else False,
                  "servo_reference_memory": importlib.util.find_spec('roboticrover_pi3.servo_memory') is not None,
                  "full_pwm_controls": getattr(__import__('roboticrover_pi3.motors',fromlist=['PWM_FULL_SCALE']),'PWM_FULL_SCALE',0) == 255,
                  "direct_pwm_controls": getattr(__import__('roboticrover_pi3.motors',fromlist=['DIRECT_PWM_CONTROL']),'DIRECT_PWM_CONTROL',False),
                  "serial_auto_recovery": getattr(__import__('roboticrover_pi3.motors',fromlist=['SERIAL_AUTO_RECOVERY']),'SERIAL_AUTO_RECOVERY',False),
                  "serial_available": importlib.util.find_spec('serial') is not None,
                  "serial_ports": [str(p) for p in Path('/dev/serial/by-id').glob('*')],
                  "requested_serial_exists": len(__import__('sys').argv)>2 and Path(__import__('sys').argv[2]).exists(),
                  "running": running, "ports": ports, "camera": camera,
                  "ffmpeg": __import__("shutil").which("ffmpeg")}))
'''


def choose_mode(value=None, *, dry_run=False):
    if value in ('1', '2', '3', '4'):
        return int(value)
    if value != 'menu':
        if dry_run:
            print('Plano automático: exemplo local; na execução real o servidor será detectado sem menu.', flush=True)
            return 1
        from roboticrover_pi3.competition import Arena
        try:
            arena = Arena.from_env()
        except (ValueError, TypeError):
            print('Servidor do professor não configurado; modo local automático.', flush=True)
            return 1
        try:
            for port in (arena.port, 8889):
                with socket.create_connection((arena.host, port), timeout=1.5):
                    pass
        except OSError:
            print('Servidor do professor indisponível; modo local automático.', flush=True)
            return 1
        print('Servidor do professor acessível; modo competição automático.', flush=True)
        return 2
    print("1 = servidor do professor não é alcançável (comunicação local)")
    print("2 = servidor do professor é alcançável (modo competição)")
    print("3 = conectar somente o Wi-Fi da Pi à LabIoT")
    print("4 = conectar somente o Wi-Fi da Pi à ARENA-5G")
    print("O servidor pode funcionar sem internet; a opção 2 exige acesso pela rede local.")
    while True:
        value = input("Escolha 1, 2, 3 ou 4: ").strip()
        if value in ("1", "2", "3", "4"):
            return int(value)
        print("Digite apenas 1, 2, 3 ou 4.")


def port_free(port, kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as sock:
        if kind == socket.SOCK_STREAM:
            # Conexões de uma execução encerrada podem permanecer em TIME_WAIT.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))
            if kind == socket.SOCK_STREAM:
                sock.listen(1)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise RuntimeError(f"Não foi possível verificar a porta {port}: {exc}") from exc
            raise RuntimeError(f"Porta {port} ocupada no Mac. Pare o processo anterior antes de iniciar.") from exc


def require_connection(host, port):
    try:
        with socket.create_connection((host, port), timeout=3):
            pass
    except OSError as exc:
        raise RuntimeError(f"Sem acesso a {host}:{port}. Verifique a rede ou escolha o modo 1.") from exc


def build_commands(mode, mac_ip, pi_dir, config, camera_fps=15):
    python = f"{pi_dir}/apps/rover/.venv/bin/python"
    remote = [
        ["rover", [python, "-m", "roboticrover_pi3.competition_rover" if mode == 2 else "roboticrover_pi3"]],
        ["camera", [python, "-m", "roboticrover_pi3.camera", "--relay-host", "127.0.0.1",
                    "--relay-port", "5002", "--relay-transport", "udp", "--fps", str(camera_fps), "--preview-fps", "1"]],
        ["publicador", [python, "-m", "roboticrover_pi3.competition_video", "--listen-host", "127.0.0.1",
                        "--listen-port", "5002", "--transport", "udp", "--basic", "--destination",
                        f"http://{mac_ip}:8890/rover/{config['COMPETITION_TEAM']}/whip"]],
    ]
    forward = [str(PYTHON), "-m", "roboticrover_pi3.competition_forward", "--host", mac_ip]
    if mode == 1:
        forward.append("--local-only")
    vision = [str(PYTHON), "-m", "roboticrover_pi3.station_vision",
              "--whep", f"http://127.0.0.1:8890/rover/{config['COMPETITION_TEAM']}/whep"]
    if mode == 2:
        vision.append("--competition-detections")
    local = [
        ["mqtt", [str(ROOT / ".venv/bin/mosquitto"), "-c", str(ROOT / "infra/mqtt/mosquitto.local.conf")], 1883],
        ["video", forward, 8890],
        ["visao", vision, 8891],
        ["dashboard", ["node-red", "--userDir", str(ROOT / ".runtime/pi3-bootstrap/node-red"),
                       "--settings", str(ROOT / "apps/station/node-red/settings.js"),
                       str(ROOT / "apps/station/node-red/flows.json")], 1880],
    ]
    if mode == 2:
        local.append(["ponte-mqtt", [str(PYTHON), "-m", "roboticrover_pi3.competition_station"], None])
    return local, remote


class RemoteSessionError(RuntimeError):
    """Falha recuperável na sessão que supervisiona os serviços da Pi."""


class Launcher:
    def __init__(self, args, mode, config):
        self.args, self.mode, self.config = args, mode, config
        self.processes = []
        self.logs = []
        self.remote = None
        self.remote_reader = None
        self.remote_log = None
        self.remote_log_lock = threading.Lock()
        self.remote_last_ack = None
        self.remote_last_sent = None
        self.remote_ack_delayed = False
        self.remote_ready = threading.Event()
        self.remote_stopped = threading.Event()
        self.messages = []
        self.remote_environment = None
        self.stopping = threading.Event()
        self.master = False
        self.master_pid = None
        self.socket_dir = Path(tempfile.mkdtemp(prefix="rr-start-", dir="/tmp"))
        self.socket = str(self.socket_dir / "ssh.sock")
        self.run_id = "comunicacao-" + time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"

    def ssh(self, *extra):
        return ["ssh", "-4", "-S", self.socket, "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                *extra, self.args.pi]

    def ssh_result(self, command, *, timeout, label):
        """Capture a bounded SSH query while allowing Ctrl+C to cancel promptly."""
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + timeout
        try:
            while not self.stopping.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RemoteSessionError(f"{label}: a Pi não respondeu em {timeout} segundos.")
                try:
                    stdout, stderr = process.communicate(timeout=min(.2, remaining))
                    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    continue
            raise KeyboardInterrupt
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            process.stdout.close()
            process.stderr.close()

    def connect(self, *, interactive=True):
        if not interactive:
            result = self.ssh_result(self.ssh("-O", "check"), timeout=3, label="Verificação da sessão SSH")
            if result.returncode == 0:
                return
            self.master_pid = None
            Path(self.socket).unlink(missing_ok=True)
        command = ["ssh", "-4", "-M", "-f", "-N", "-S", self.socket, "-o", "ControlMaster=yes",
                   "-o", "ControlPersist=no", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5",
                   "-o", "ServerAliveCountMax=12", "-o", "ExitOnForwardFailure=yes",
                   "-o", "StrictHostKeyChecking=accept-new"]
        if self.mode == 1:
            command += ["-R", "127.0.0.1:18883:127.0.0.1:1883"]
        if interactive:
            print(f"Conectando a {self.args.pi}. Digite a senha SSH se ela for solicitada.", flush=True)
        else:
            command += ["-o", "BatchMode=yes"]
        self.master = True
        if interactive:
            subprocess.run(command + [self.args.pi], check=True)
        else:
            result = self.ssh_result(command + [self.args.pi], timeout=12, label="Reconexão SSH")
            if result.returncode:
                raise RemoteSessionError(result.stderr.strip() or "Não foi possível reconectar o SSH.")
        result = self.ssh_result(self.ssh("-O", "check"), timeout=3, label="Confirmação da sessão SSH")
        match = re.search(r"pid=(\d+)", result.stderr)
        if result.returncode or match is None:
            raise RemoteSessionError("A conexão SSH não confirmou o compartilhamento da sessão.")
        self.master_pid = int(match.group(1))

    def reconnect(self):
        try:
            self.connect(interactive=False)
        except RemoteSessionError as exc:
            if "Permission denied" not in str(exc):
                raise
            if self.stopping.is_set():
                raise KeyboardInterrupt
            print("A conexão SSH anterior foi perdida e a Pi exige autenticação novamente.", flush=True)
            self.connect(interactive=True)

    def check_pi(self):
        python = self.args.pi_dir + "/apps/rover/.venv/bin/python"
        command = shlex.join([python, "-c", REMOTE_CHECK, self.args.pi_dir, self.args.serial_port])
        result = self.ssh_result(self.ssh() + [command], timeout=25, label="Verificação da instalação na Pi")
        if result.returncode == 255:
            raise RemoteSessionError("Falha de comunicação SSH ao verificar a Pi: " + result.stderr.strip()[-600:])
        if result.returncode:
            raise RuntimeError("Não foi possível verificar a instalação na Pi:\n" + result.stderr.strip())
        info = json.loads(result.stdout)
        if not info.get("mission_events"):
            raise RuntimeError("Atualize o código apps/rover/roboticrover_pi3 na Pi: falta a integração de missão/manual/publicação.")
        if not info.get('station_navigation'):
            raise RuntimeError('Atualize apps/rover/roboticrover_pi3 na Pi antes de iniciar: falta o seguidor AprilTag comandado pela estação.')
        if not info.get('search_pose'):
            raise RuntimeError('Atualize os módulos da Pi: falta a preparação do braço antes de BUSCA.')
        if info.get('navigation_controls_revision', 0) < 4:
            raise RuntimeError('Atualize os módulos da Pi: faltam as correções de envio automático e o bloqueio da AprilTag 0.')
        if info["missing"]:
            raise RuntimeError("Faltam módulos na Pi: " + ", ".join(info["missing"]))
        if not info.get("speed_controls"):
            raise RuntimeError("Atualize todo apps/rover/roboticrover_pi3 na Pi: o cliente instalado ainda não aplica os sliders de velocidade linear/angular.")
        if not info.get('integrated_controls'):
            raise RuntimeError('Atualize apps/rover/roboticrover_pi3 na Pi: falta o controle integrado de rodas e servos RR2.')
        if not info.get('station_clock'):
            raise RuntimeError('Atualize os módulos da Pi: falta a referência de tempo sincronizada com a estação.')
        if not info.get('servo_reference_memory'):
            raise RuntimeError('Atualize apps/rover/roboticrover_pi3 na Pi: falta a memória de referências de Punho/Garra.')
        if not info.get('full_pwm_controls'):
            raise RuntimeError('Atualize apps/rover/roboticrover_pi3 na Pi: falta o controle dos sliders na escala PWM 0–255.')
        if not info.get('direct_pwm_controls'):
            raise RuntimeError('Atualize apps/rover/roboticrover_pi3 na Pi: falta o PWM direto e a correção dos sentidos.')
        if self.args.motor_backend == 'serial':
            if not info.get('serial_auto_recovery'):
                raise RuntimeError('Atualize os módulos da Pi: falta a recuperação automática da serial e do controle manual.')
            if not info.get('serial_available'):
                raise RuntimeError('Instale pyserial na venv da Pi antes de usar o backend serial.')
            ports = info.get('serial_ports', [])
            preferred = [p for p in ports if any(name in p.lower() for name in ('arduino','mega'))]
            if self.args.serial_port == 'auto' and len(preferred or ports) > 1:
                raise RuntimeError('Porta do Mega ambígua; informe --serial-port.')
            if self.args.serial_port == 'auto' and not (preferred or ports):
                print('Aviso: Mega USB ausente; a aplicação iniciará e aguardará reconexão automática.', flush=True)
            if self.args.serial_port != 'auto' and not info.get('requested_serial_exists'):
                print('Aviso: porta do Mega ausente; a aplicação iniciará e aguardará essa porta.', flush=True)
        if info["running"] or info["ports"]:
            raise RuntimeError("Já há processos/portas do Rover ativos na Pi. Pare-os primeiro: " +
                               json.dumps({"processos": info["running"], "portas": info["ports"]}))
        if not info["camera"] or not info["ffmpeg"]:
            raise RuntimeError("A Pi precisa da webcam USB conectada e do FFmpeg instalado.")
        if len(info["connection"]) != 4:
            raise RuntimeError("Não foi possível obter o IP do Mac pela conexão SSH. Use --mac-ip.")
        mac_ip = self.args.mac_ip or info["connection"][0]
        address = ipaddress.ip_address(mac_ip)
        if address.version != 4:
            raise RuntimeError("Use --mac-ip com o IPv4 do Mac acessível pela Pi.")
        if self.mode == 2:
            check = shlex.join([python, "-c", "import socket,sys; socket.create_connection((sys.argv[1],int(sys.argv[2])),timeout=3).close()",
                                self.config["COMPETITION_HOST"], self.config["COMPETITION_MQTT_PORT"]])
            result = self.ssh_result(self.ssh() + [check], timeout=10, label="Verificação da rede do professor na Pi")
            if result.returncode == 255:
                raise RemoteSessionError("O SSH interrompeu a verificação da rede do professor.")
            if result.returncode:
                if self.args.mode in (None, 'auto') and self.remote_environment is None:
                    print('A Pi não alcança o professor; iniciando em modo local automático.', flush=True)
                    forward = self.ssh('-O', 'forward', '-R', '127.0.0.1:18883:127.0.0.1:1883')
                    result = self.ssh_result(forward, timeout=10, label="Abertura do túnel MQTT")
                    if result.returncode == 255:
                        raise RemoteSessionError("O SSH interrompeu a abertura do túnel MQTT.")
                    if result.returncode:
                        raise RuntimeError('Não foi possível abrir o túnel MQTT local: '+result.stderr.strip())
                    self.mode = 1
                else:
                    raise RuntimeError("A Pi não alcança o broker do professor. Verifique a rede ou use o modo 1.")
        print(f"IP do Mac para o vídeo: {mac_ip}; IP da Pi: {info['connection'][2]}", flush=True)
        return mac_ip

    def select_wifi(self, selected):
        helper = ["sudo", "-n", "/usr/bin/python3", "-I",
                  "/usr/local/libexec/roboticrover/arena_wifi.py", "--select", selected]
        name = "LabIoT" if selected == "lab" else "ARENA-5G"
        print(f"Solicitando {name} na Pi. Uma troca de rede pode interromper este SSH.", flush=True)
        process = subprocess.Popen(self.ssh() + [shlex.join(helper)], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   start_new_session=True)
        try:
            output, _ = process.communicate(timeout=45)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                output, _ = process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                output, _ = process.communicate()
        records = []
        for line in output.splitlines():
            try:
                record = json.loads(line)
                if isinstance(record, dict):
                    records.append(record)
            except ValueError:
                pass
        errors = [record["error"] for record in records if record.get("error")]
        if errors:
            raise RuntimeError(errors[-1])
        confirmed = next((record for record in reversed(records) if record.get("connected")), None)
        if confirmed:
            print("Rede da Pi confirmada: " + confirmed["ssid"] + " · " + confirmed.get("address", ""), flush=True)
        elif any(record.get("accepted") for record in records):
            print("A Pi aceitou a troca, mas o SSH encerrou antes da confirmação.\n"
                  f"Conecte o Mac à {name} e reconecte a puc.local para conferir o novo endereço.", flush=True)
        else:
            raise RuntimeError("Não foi possível selecionar o Wi-Fi. Instale primeiro infra/network na Pi "
                               "com sudo e autorize o usuário do SSH. " + output.strip()[-600:])
        print("A escolha vale até reiniciar a Pi ou selecionar auto. Nenhum serviço do Rover foi iniciado.", flush=True)

    def ensure_running(self, *, check_remote=True):
        for name, process in self.processes:
            if process.poll() is not None:
                raise RuntimeError(f"{name} encerrou (código {process.returncode}). Consulte {RUNTIME / (self.run_id + '-' + name + '.log')}")
        if check_remote and self.remote is not None and self.remote.poll() is not None:
            if self.remote_reader is not None:
                self.remote_reader.join(timeout=.5)
            raise RemoteSessionError(f"Sessão SSH da Pi encerrou (código {self.remote.returncode}). " +
                                     " ".join(self.messages[-3:]) +
                                     f" Consulte {RUNTIME / (self.run_id + '-ssh.log')}")
        if check_remote and self.remote_last_ack is not None and not self.remote_ack_delayed:
            age = time.monotonic() - self.remote_last_ack
            if age > 12:
                self.remote_ack_delayed = True
                self.record_remote(json.dumps({"keepalive_ack_delayed_s": round(age, 3)}))
                print("Aviso: a Pi está sem confirmar as renovações da sessão. "
                      "Aguardando a comunicação sem reiniciar os serviços imediatamente.", flush=True)

    def record_remote(self, line):
        with self.remote_log_lock:
            self.remote_log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line.rstrip() + "\n")
            self.remote_log.flush()

    def renew_remote(self):
        try:
            now = time.monotonic()
            if self.remote_last_sent is not None and now - self.remote_last_sent >= 3:
                self.record_remote(json.dumps({"station_keepalive_gap_s": round(now - self.remote_last_sent, 3)}))
            self.remote.stdin.write("keepalive\n")
            self.remote.stdin.flush()
            self.remote_last_sent = time.monotonic()
        except (OSError, ValueError) as exc:
            raise RemoteSessionError("O canal SSH da Pi deixou de aceitar a renovação da sessão.") from exc

    def start_local(self, name, command, environment, port):
        log = (RUNTIME / (self.run_id + "-" + name + ".log")).open("a")
        self.logs.append(log)
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append((name, process))
        print(f"Mac: {name} iniciado (PID {process.pid}).", flush=True)
        if port:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                self.ensure_running()
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        return
                except OSError:
                    time.sleep(.1)
            raise RuntimeError(f"{name} não abriu a porta {port} a tempo.")

    def synchronize_clock(self):
        python = self.args.pi_dir + '/apps/rover/.venv/bin/python'
        process = subprocess.Popen(self.ssh()+[shlex.join([python,'-u','-c',REMOTE_CLOCK])],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def receive(timeout):
            deadline=time.monotonic()+timeout
            data=bytearray()
            while time.monotonic()<deadline:
                if self.stopping.is_set():
                    raise KeyboardInterrupt
                if not select.select([process.stdout],[],[],min(.2,max(0,deadline-time.monotonic())))[0]:
                    continue
                part=os.read(process.stdout.fileno(),1024)
                if not part:
                    raise RemoteSessionError('SSH encerrou durante sincronização de tempo.')
                data.extend(part)
                if len(data)>4096:
                    raise RemoteSessionError('Resposta de tempo inválida.')
                if b'\n' in data:
                    return bytes(data).split(b'\n',1)[0].decode('ascii')
            raise RemoteSessionError('Sem resposta da Pi para sincronização de tempo.')
        try:
            if receive(15)!='ready':
                raise RemoteSessionError('A Pi não confirmou a sincronização de tempo.')
            samples=[]
            for _ in range(5):
                epoch=time.time(); started=time.monotonic()
                process.stdin.write(b'ping\n'); process.stdin.flush()
                reply=json.loads(receive(3)); elapsed=time.monotonic()-started
                if abs((time.time()-epoch)-elapsed)>.02:
                    continue
                samples.append((elapsed,epoch+elapsed/2,reply))
            if not samples:
                raise RemoteSessionError('Relógio do Mac mudou durante a sincronização; tente novamente.')
            elapsed,epoch,reply=min(samples,key=lambda item:item[0])
            if elapsed>.2:
                raise RemoteSessionError('Rede com incerteza de tempo acima de 100 ms; não é possível validar movimentos curtos.')
            print(f"Tempo Mac–Pi sincronizado: diferença de relógio {(reply['epoch']-epoch)*1000:+.1f} ms; incerteza ±{elapsed*500:.1f} ms.",flush=True)
            return {'STATION_CLOCK_EPOCH':repr(epoch),'STATION_CLOCK_MONOTONIC':repr(reply['monotonic']),
                    'STATION_CLOCK_UNCERTAINTY':repr(elapsed/2),'STATION_CLOCK_BOOT_ID':reply['boot_id'],
                    'STATION_CLOCK_KIND':'raw'}
        except (OSError,ValueError) as exc:
            raise RemoteSessionError('Falha ao sincronizar tempo com a Pi: '+str(exc)) from exc
        finally:
            if process.stdin:
                try: process.stdin.close()
                except OSError: pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait()
            process.stdout.close(); process.stderr.close()

    def start_remote(self, commands, environment):
        # Preserve the launch configuration even if the first clock exchange fails.
        # Clock references belong only to this attempt and must be refreshed on recovery.
        self.remote_environment = dict(environment)
        environment = dict(self.remote_environment, **self.synchronize_clock())
        self.remote_ready.clear()
        self.remote_stopped.clear()
        self.messages.clear()
        self.remote_last_ack = None
        self.remote_last_sent = None
        self.remote_ack_delayed = False
        if self.remote_log is None:
            self.remote_log = (RUNTIME / (self.run_id + "-ssh.log")).open("a")
            self.logs.append(self.remote_log)
        python = self.args.pi_dir + "/apps/rover/.venv/bin/python"
        command = shlex.join([python, "-u", "-c", REMOTE_RUNNER])
        self.remote = subprocess.Popen(self.ssh() + [command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, start_new_session=True)
        remote = self.remote
        def read_messages():
            for line in remote.stdout:
                self.record_remote(line)
                try:
                    data = json.loads(line)
                except ValueError:
                    self.messages.append(line.strip())
                    self.messages[:] = self.messages[-10:]
                    print("SSH: " + line.strip(), flush=True)
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("keepalive") or data.get("ready"):
                    if self.remote_ack_delayed:
                        print("Pi: confirmação da sessão recuperada; serviços preservados.", flush=True)
                    self.remote_last_ack = time.monotonic()
                    self.remote_ack_delayed = False
                if data.get("keepalive"):
                    continue
                self.messages.append(line.strip())
                self.messages[:] = self.messages[-10:]
                if data.get("ready"):
                    print("Pi: Rover, webcam e publicador WebRTC iniciados.", flush=True)
                    print("Logs na Pi: " + ", ".join(data["logs"]), flush=True)
                    self.remote_ready.set()
                if data.get("stopped"):
                    self.remote_stopped.set()
                if data.get("error"):
                    print("Pi: " + data["error"] + (" · log: " + data["log"] if data.get("log") else ""), flush=True)

        self.remote_reader = threading.Thread(target=read_messages, daemon=True)
        self.remote_reader.start()
        try:
            remote.stdin.write(json.dumps({"directory": self.args.pi_dir, "run_id": self.run_id,
                                          "commands": commands, "environment": environment,
                                          "lease_timeout_s": REMOTE_LEASE_SECONDS}) + "\n")
            remote.stdin.flush()
            self.remote_last_sent = time.monotonic()
        except (OSError, ValueError) as exc:
            raise RemoteSessionError("O SSH encerrou antes de receber os comandos da Pi.") from exc
        deadline = time.monotonic() + 15
        while not self.remote_ready.wait(.1):
            self.ensure_running()
            if time.monotonic() - self.remote_last_sent >= 1:
                self.renew_remote()
            if time.monotonic() >= deadline:
                raise RemoteSessionError("A Pi não confirmou a inicialização dos processos.")

    def release_remote_channel(self):
        """Fecha somente o canal desta execução e espera o supervisor antigo parar."""
        remote = self.remote
        if remote is None:
            return
        if remote.stdin and not remote.stdin.closed:
            try:
                remote.stdin.write("stop\n")
                remote.stdin.flush()
            except (OSError, ValueError):
                pass
            try:
                remote.stdin.close()
            except OSError:
                pass
        if remote.poll() is None:
            # Não bloqueia indefinidamente num transporte de rede interrompido.
            remote.terminate()
        try:
            remote.wait(timeout=3)
        except subprocess.TimeoutExpired:
            remote.kill()
            remote.wait()
        if self.remote_reader is not None:
            self.remote_reader.join(timeout=2)
            if self.remote_reader.is_alive():
                raise RemoteSessionError("Aguardando o encerramento do leitor da sessão SSH anterior.")
        for pipe in (remote.stdin, remote.stdout):
            if pipe and not pipe.closed:
                try:
                    pipe.close()
                except OSError:
                    pass
        self.remote = None
        self.remote_reader = None

    def recover_remote(self, stopping):
        print("Comunicação com a Pi interrompida. A dashboard e os serviços do Mac permanecem ativos.\n"
              "Aguardando a Pi para reconectar; movimentos anteriores não serão retomados.", flush=True)
        last_error = None
        last_report = 0
        while not stopping.is_set():
            self.ensure_running(check_remote=False)
            try:
                self.release_remote_channel()
                self.reconnect()
                if stopping.is_set():
                    return False
                mac_ip = self.check_pi()
                _, commands = build_commands(self.mode, mac_ip, self.args.pi_dir, self.config, self.args.camera_fps)
                if stopping.is_set():
                    return False
                self.start_remote(commands, self.remote_environment)
                print("Comunicação com a Pi recuperada. Solicite MANUAL ou BUSCA novamente na dashboard.", flush=True)
                return True
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                message = str(exc)
                now = time.monotonic()
                if message != last_error or now - last_report >= 30:
                    print("Reconexão pendente: " + message, flush=True)
                    last_error, last_report = message, now
                stopping.wait(3)
        return False

    def close(self):
        print("\nEncerrando os processos iniciados por este programa…", flush=True)
        if self.remote is not None:
            if self.remote.stdin and not self.remote.stdin.closed:
                try:
                    self.remote.stdin.write("stop\n")
                    self.remote.stdin.flush()
                    self.remote.stdin.close()
                except (OSError, BrokenPipeError):
                    pass
            try:
                self.remote.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.remote.terminate()
                try:
                    self.remote.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.remote.kill()
                    self.remote.wait()
            if not self.remote_stopped.wait(.5):
                print("Sem confirmação de encerramento da Pi. Se a rede caiu, confira os processos nela.", flush=True)
            if self.remote_reader is not None:
                self.remote_reader.join(timeout=2)
        for _, process in reversed(self.processes):
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + 8
        for _, process in reversed(self.processes):
            try:
                process.wait(timeout=max(.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        for log in self.logs:
            log.close()
        if self.master:
            closed = False
            try:
                result = subprocess.run(self.ssh("-O", "exit"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=3)
                closed = result.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                pass
            if not closed and self.master_pid is not None:
                try:
                    os.kill(self.master_pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        shutil.rmtree(self.socket_dir, ignore_errors=True)
        print("Processos do Mac encerrados.", flush=True)


def select_wifi_only(args, mode):
    selected = "lab" if mode == 3 else "arena"
    helper = ["sudo", "-n", "/usr/bin/python3", "-I",
              "/usr/local/libexec/roboticrover/arena_wifi.py", "--select", selected]
    if args.dry_run:
        print("Pi / somente rede: " + shlex.join(helper))
        return
    if not shutil.which("ssh"):
        raise RuntimeError("Comando necessário não encontrado: ssh")
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / "inicia_comunicacao.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Encerre a execução de comunicação antes de trocar a rede da Pi.") from exc
        launcher = Launcher(args, mode, {})
        try:
            launcher.connect()
            launcher.select_wifi(selected)
        finally:
            launcher.close()


def main():
    if not PYTHON.exists():
        raise SystemExit("Ambiente Python ausente: prepare .venv na raiz do projeto.")
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        os.execv(str(PYTHON), [str(PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]])
    from dotenv import load_dotenv
    from roboticrover_pi3.competition import Arena, host_address

    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("auto", "menu", "1", "2", "3", "4"), default='auto',
                        help="auto detecta professor/local (padrão); menu pergunta; 1 local; 2 professor; 3/4 somente Wi-Fi")
    parser.add_argument("--pi", default=os.getenv("ROVER_SSH", "puc@puc.local"))
    parser.add_argument("--pi-dir", default="/home/puc/RoboticRover")
    parser.add_argument("--mac-ip", help="IPv4 do Mac; por padrão é obtido da sessão SSH")
    parser.add_argument('--camera-fps', type=int, choices=(15, 30), default=15,
                        help='FPS da câmera do Rover: 15 para estabilidade ou 30 para maior fluidez')
    parser.add_argument("--motor-backend", choices=("simulation", "serial"), default="serial",
                        help="serial controla motores e servos (padrão); simulation desativa a atuação física")
    parser.add_argument("--serial-port", default="auto", help="auto escolhe um único Mega USB; ou /dev/serial/by-id/...")
    parser.add_argument("--motor-pwm", type=int, default=255, help="Limite da saída PWM (1..255; padrão 255), sem reescalar os sliders")
    parser.add_argument('--motor-firmware', choices=('integrated','traction'), default='integrated', help='integrated=RR2 com servos; traction=rover_manual RR1')
    parser.add_argument('--motor-ramp', type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument("--invert-left", action="store_true", help="Inverte a roda esquerda em relação à montagem padrão corrigida")
    parser.add_argument("--invert-right", action="store_true", help="Inverte a roda direita em relação à montagem padrão corrigida")
    parser.add_argument("--dry-run", action="store_true", help="Exibe o plano sem iniciar processos ou SSH")
    args = parser.parse_args()
    if args.motor_ramp:
        print('PWM direto: --motor-ramp é legado e não aplica aceleração.', flush=True)
        args.motor_ramp = 0
    if not re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+", args.pi):
        parser.error("Use --pi usuario@IP ou usuario@hostname")
    if not args.pi_dir.startswith("/") or any(char in args.pi_dir for char in "\n\r\0"):
        parser.error("--pi-dir deve ser um caminho absoluto válido")
    mode = choose_mode(args.mode, dry_run=args.dry_run)
    if mode in (3, 4):
        select_wifi_only(args, mode)
        return
    from roboticrover_pi3.motors import MotorConfig
    from roboticrover_pi3.navigation import NavigationConfig
    try:
        NavigationConfig.from_env()
        MotorConfig(backend=args.motor_backend, port=args.serial_port, pwm=args.motor_pwm,
                    firmware=args.motor_firmware, ramp_pwm_per_sec=args.motor_ramp,
                    servo_deg_per_sec=int(os.getenv('SERVO_MAX_DEG_PER_SEC','90')),
                    servo_limits=tuple(tuple(v) for v in json.loads(os.getenv('SERVO_LIMITS_DEG','[[0,180],[0,180],[0,300],[0,300]]'))))
    except (ValueError,TypeError) as exc:
        parser.error(str(exc))
    if mode == 2:
        arena = Arena.from_env()
    else:
        team = os.getenv('COMPETITION_TEAM', 'rover04')
        if not re.fullmatch(r'rover[0-9]{2}', team):
            team = 'rover04'
        arena = Arena('127.0.0.1', team, os.getenv('COMPETITION_PASSWORD') or secrets.token_urlsafe(24))
    config = {"COMPETITION_HOST": arena.host, "COMPETITION_TEAM": arena.team,
              "COMPETITION_PASSWORD": arena.password, "COMPETITION_MQTT_PORT": str(arena.port)}
    if args.dry_run:
        print(f"Tração: {args.motor_backend}; PWM máximo {args.motor_pwm}; porta {args.serial_port or 'não utilizada'}")
        mac_ip = args.mac_ip or "IP_MAC_OBTIDO_PELO_SSH"
        local, remote = build_commands(mode, mac_ip, args.pi_dir, config, args.camera_fps)
        for name, command, _ in local:
            print("Mac / " + name + ": " + shlex.join(command))
        if mode == 1:
            print("SSH: túnel reverso 127.0.0.1:18883 → MQTT do Mac em 127.0.0.1:1883")
        for name, command in remote:
            print("Pi / " + name + ": " + shlex.join(command))
        print("Dashboard: WHEP em http://127.0.0.1:8890/rover/" + arena.team + "/whep")
        return
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / "inicia_comunicacao.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Já existe uma execução de inicia_comunicacao.py ativa.")
        for name in ("ssh", "node-red"):
            if not shutil.which(name):
                raise SystemExit(f"Comando necessário não encontrado: {name}")
        for file in (ROOT / ".venv/bin/mosquitto", ROOT / ".runtime/mediamtx-v1.21.4/mediamtx"):
            if not os.access(file, os.X_OK):
                raise SystemExit(f"Executável necessário não encontrado: {file}")
        for port, kind in ((1883, socket.SOCK_STREAM), (1880, socket.SOCK_STREAM),
                           (8890, socket.SOCK_STREAM), (8891, socket.SOCK_STREAM), (8190, socket.SOCK_DGRAM)):
            port_free(port, kind)
        if mode == 2:
            try:
                for port in (arena.port, 8889):
                    require_connection(arena.host, port)
            except RuntimeError:
                if args.mode != 'auto':
                    raise
                print('Servidor deixou de responder; iniciando em modo local automático.', flush=True)
                mode = 1
        launcher = Launcher(args, mode, config)
        stopping = launcher.stopping
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(signum, lambda *_: stopping.set())
        try:
            launcher.connect()
            last_error = None
            last_report = 0
            while not stopping.is_set():
                try:
                    launcher.reconnect()
                    mac_ip = launcher.check_pi()
                    break
                except RemoteSessionError as exc:
                    message = str(exc)
                    now = time.monotonic()
                    if message != last_error or now - last_report >= 30:
                        print("Inicialização aguardando a Pi: " + message, flush=True)
                        last_error, last_report = message, now
                    stopping.wait(3)
            if stopping.is_set():
                return
            mode = launcher.mode
            local, remote = build_commands(mode, mac_ip, args.pi_dir, config, args.camera_fps)
            environment = dict(os.environ, **config, NODE_RED_HOST="127.0.0.1", PORT="1880",
                               MQTT_HOST="127.0.0.1", MQTT_PORT="1883", COMPETITION_LOCAL_MQTT_PORT="1883",
                               ROVER_CAMERA_PROTOCOL="whep", ROVER_CAMERA_HEALTH_URL="",
                               STATION_VISION_URL="http://127.0.0.1:8891/vision",
                               NAVIGATION_SOURCE=os.getenv("NAVIGATION_SOURCE", "station-navigation"),
                               ROVER_CAMERA_URL=f"http://127.0.0.1:8890/rover/{arena.team}/whep",
                               COMPETITION_ARENA_URL=f"http://{host_address(arena.host)}:8080/arena.html" if mode == 2 else "",
                               COMPETITION_ARENA_WHEP_URL=f"http://{host_address(arena.host)}:8889/arena/whep" if mode == 2 else "")
            for name, command, port in local:
                if stopping.is_set():
                    return
                launcher.start_local(name, command, environment, port)
            remote_environment = dict(config, MQTT_HOST="127.0.0.1", MQTT_PORT="18883", MQTT_CLIENT_ID="roboticrover-pi3",
                                      MQTT_USER="", MQTT_USERNAME="", MQTT_PASSWORD="", ENABLE_MOCK_TELEMETRY="false",
                                      COMPETITION_MOCK_BATTERY="0", COMPETITION_TELEMETRY_DIR=".runtime/competition")
            # A CLI escolhe o backend; o padrão operacional é serial, sem herdar um .env remoto antigo.
            remote_environment.update(MOTOR_BACKEND=args.motor_backend, MOTOR_SERIAL_PORT=args.serial_port,
                                      MOTOR_PWM=str(args.motor_pwm), MOTOR_LEASE_MS="300",
                                      MOTOR_FIRMWARE=args.motor_firmware, MOTOR_RAMP_PWM_PER_SEC=str(args.motor_ramp),
                                      SERVO_MAX_DEG_PER_SEC=os.getenv('SERVO_MAX_DEG_PER_SEC','90'),
                                      SERVO_LIMITS_DEG=os.getenv('SERVO_LIMITS_DEG','[[0,180],[0,180],[0,300],[0,300]]'),
                                      MOTOR_INVERT_LEFT="1" if args.invert_left else "0",
                                      MOTOR_INVERT_RIGHT="1" if args.invert_right else "0",
                                      NAVIGATION_SOURCE=os.getenv("NAVIGATION_SOURCE", "station-navigation"),
                                      STATION_SOURCE=os.getenv("STATION_SOURCE", "station-nodered"))
            for key, default in (('NAVIGATION_CLEARANCE_M', '.10'), ('NAVIGATION_UNCERTAINTY_M', '.08'),
                                 ('NAVIGATION_MAX_PWM', '160'), ('NAVIGATION_MIN_PWM', '160'),
                                 ('NAVIGATION_TURN_PWM', '65')):
                remote_environment[key] = os.getenv(key, default)
            try:
                launcher.start_remote(remote, remote_environment)
            except RemoteSessionError as exc:
                print("Aviso: " + str(exc), flush=True)
                if not launcher.recover_remote(stopping):
                    return
            print("\nServiços iniciados. Dashboard: http://127.0.0.1:1880/dashboard", flush=True)
            print(f"Controle: {args.motor_backend}; firmware {args.motor_firmware}; PWM máximo {args.motor_pwm}; porta {args.serial_port}.", flush=True)
            print(f"Vídeo local: http://127.0.0.1:8890/rover/{arena.team}", flush=True)
            print("Câmeras automáticas na dashboard: Rover" + (" e Arena." if mode == 2 else "; Arena disponível no modo 2."), flush=True)
            print("YOLO na estação: identificação automática ao entrar no MANUAL; última peça salva para publicação.", flush=True)
            print(f"Logs do Mac: {RUNTIME}/{launcher.run_id}-*.log", flush=True)
            print("Pressione Ctrl+C para encerrar todos os processos desta execução.", flush=True)
            last_keepalive = time.monotonic()
            while not stopping.wait(.25):
                try:
                    launcher.ensure_running()
                    if time.monotonic() - last_keepalive >= 1:
                        launcher.renew_remote()
                        last_keepalive = time.monotonic()
                except RemoteSessionError as exc:
                    print("Aviso: " + str(exc), flush=True)
                    if not launcher.recover_remote(stopping):
                        break
                    last_keepalive = 0
        finally:
            launcher.close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print("Erro: " + str(exc), file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nInicialização cancelada.")
