"""Tração USB opt-in. Nenhum movimento é renovado sem um novo comando MQTT."""
from __future__ import annotations

from dataclasses import dataclass
import binascii
import math
import json
import os
from pathlib import Path
import secrets
import time

from .protocol import DEFAULT_SPEED_PCT, drive_vector
from .servo_memory import ServoReferenceMemory

MAX_FRAME = 128
PWM_FULL_SCALE = 255
DIRECT_PWM_CONTROL = True
SERIAL_AUTO_RECOVERY = True
DRIVE_POLARITY = -1  # Current Rover wiring: negative electrical PWM moves forward.
OPCODES = {"HELLO": 1, "ARM": 2, "WHEELS": 3, "STOP": 4, "DISARM": 5,
           "CAPS": 6, "SERVO": 7, "STATE": 8, "SRATE": 9, "RAMP": 10, "SINIT": 11}


class MotorError(RuntimeError):
    pass


class MotionExpired(MotorError):
    """The current reference expired; the serial link itself remains usable."""


class WatchdogDisarmed(MotorError):
    """The Mega expired the previous reference before a new WHEELS frame."""


class CommandRejected(MotorError):
    """A local/joint command failed while the USB connection is still usable."""


@dataclass(frozen=True)
class MotorConfig:
    backend: str = "simulation"
    port: str = "auto"
    pwm: int = PWM_FULL_SCALE
    lease_ms: int = 300
    ack_timeout: float = 0.15
    reset_delay: float = 2.0
    invert_left: bool = False
    invert_right: bool = False
    firmware: str = "integrated"
    ramp_pwm_per_sec: int = 0  # Deprecated configuration; wheel PWM is always direct.
    servo_deg_per_sec: int = 90
    servo_limits: tuple = ((0, 180), (0, 180), (0, 300), (0, 300))

    def __post_init__(self):
        if self.backend not in ("simulation", "serial"):
            raise ValueError("MOTOR_BACKEND deve ser simulation ou serial")
        if self.backend == "serial" and self.port != "auto" and (not self.port.startswith("/dev/") or any(c in self.port for c in "\n\r\0")):
            raise ValueError("MOTOR_SERIAL_PORT deve ser auto ou a porta /dev/ do Mega")
        if self.firmware not in ("integrated", "traction"):
            raise ValueError("MOTOR_FIRMWARE deve ser integrated (RR2) ou traction (RR1)")
        if not 0 <= self.ramp_pwm_per_sec <= 600 or not 1 <= self.servo_deg_per_sec <= 90:
            raise ValueError("Parâmetro legado de rampa deve ser 0..600; velocidade dos servos 1..90 graus/s")
        if len(self.servo_limits) != 4:
            raise ValueError("SERVO_LIMITS_DEG deve conter quatro pares de limites")
        for limits, maximum in zip(self.servo_limits, (180, 180, 300, 300)):
            if (len(limits) != 2 or any(type(v) is not int for v in limits)
                    or not 0 <= limits[0] < limits[1] <= maximum):
                raise ValueError("Limites dos servos inválidos")
        if not 1 <= self.pwm <= PWM_FULL_SCALE or not 100 <= self.lease_ms <= 500:
            raise ValueError("MOTOR_PWM deve ser 1..255 e MOTOR_LEASE_MS 100..500")
        if not math.isfinite(self.ack_timeout) or not 0.02 <= self.ack_timeout <= 0.5:
            raise ValueError("MOTOR_ACK_TIMEOUT_SEC deve ser 0.02..0.5")
        if not math.isfinite(self.reset_delay) or not 0 <= self.reset_delay <= 5:
            raise ValueError("MOTOR_RESET_DELAY_SEC deve ser 0..5")

    @classmethod
    def from_env(cls):
        return cls(os.getenv("MOTOR_BACKEND", "simulation"), os.getenv("MOTOR_SERIAL_PORT", "auto"),
                   int(os.getenv("MOTOR_PWM", str(PWM_FULL_SCALE))), int(os.getenv("MOTOR_LEASE_MS", "300")),
                   float(os.getenv("MOTOR_ACK_TIMEOUT_SEC", ".15")), float(os.getenv("MOTOR_RESET_DELAY_SEC", "2")),
                   os.getenv("MOTOR_INVERT_LEFT", "0") == "1", os.getenv("MOTOR_INVERT_RIGHT", "0") == "1",
                   os.getenv("MOTOR_FIRMWARE", "integrated"), int(os.getenv("MOTOR_RAMP_PWM_PER_SEC", "0")),
                   int(os.getenv("SERVO_MAX_DEG_PER_SEC", "90")),
                   tuple(tuple(v) for v in json.loads(os.getenv("SERVO_LIMITS_DEG", "[[0,180],[0,180],[0,300],[0,300]]"))))


def frame(session, sequence, operation, a=0, b=0, ttl=0, *, version="RR1"):
    body = f"{version}|{session:08X}|{sequence}|{operation}|{a}|{b}|{ttl}".encode("ascii")
    return body + f"|{binascii.crc_hqx(body, 0xFFFF):04X}\n".encode("ascii")


def pwm_from_fraction(value):
    # Half-away-from-zero matches the magnitude shown by Math.round in the UI.
    magnitude = math.floor(abs(value) * PWM_FULL_SCALE + .5)
    return -magnitude if value < 0 else magnitude


def parse_frame(raw, *, version="RR1"):
    if len(raw) > MAX_FRAME or not raw.endswith(b"\n"):
        raise ValueError("quadro serial incompleto/excessivo")
    try:
        body, checksum = raw[:-1].rsplit(b"|", 1)
        if len(checksum) != 4 or int(checksum, 16) != binascii.crc_hqx(body, 0xFFFF):
            raise ValueError("CRC inválido")
        received_version, session, seq, op, a, b, ttl = body.decode("ascii").split("|")
        if received_version != version or len(session) != 8:
            raise ValueError("versão inválida")
        return int(session, 16), int(seq), op, int(a), int(b), int(ttl)
    except (UnicodeError, ValueError) as exc:
        raise ValueError("quadro serial inválido") from exc


class SerialMotors:
    def __init__(self, config, *, serial_factory=None, clock=time.monotonic, sleep=time.sleep):
        self.config, self.factory, self.clock, self.sleep = config, serial_factory, clock, sleep
        self.serial = None
        self.session = secrets.randbelow(0xFFFFFFFF) + 1
        self.sequence = 0
        self.armed = False
        self.deadline = 0.0
        self.fault = None
        self.left = self.right = 0
        self.version = "RR2" if config.firmware == "integrated" else "RR1"
        self.port = config.port
        self._pending = bytearray()
        self.last_poll = float('-inf')
        self.feedback = {}
        self.servo_targets = {}
        self.servo_memory = None
        self.restored_joints = set()
        self.firmware_pwm_max = None
        self.servo_errors = {}

    def new_connection(self):
        # Retain the selected USB identity; never restore queued motion or ARM state.
        connection = SerialMotors(self.config, serial_factory=self.factory,
                                  clock=self.clock, sleep=self.sleep)
        connection.port = self.port
        return connection

    def snapshot(self):
        joints = {}
        for i in range(1, 5):
            angle = self.feedback.get(('ANGLE', i))
            measured = self.feedback.get(('AXPOS', i))
            saved = self.servo_memory.saved(i) if self.servo_memory else None
            joints[str(i)] = {'commanded_deg': angle[0] if angle else None,
                             'target_deg': self.servo_targets.get(i, angle[0] if angle else None),
                             'saved_deg': saved,
                             'reference_source': ('restored_estimate' if i in self.restored_joints else
                                                  'mega' if angle and angle[0] is not None else
                                                  'saved_estimate' if saved is not None else 'unknown'),
                             'measured_deg': measured[0] if measured else None,
                             'feedback_age_ms': round((self.clock()-measured[1])*1000) if measured else None,
                             'error': self.servo_errors.get(i),
                             'limits_deg': list(self.config.servo_limits[i-1])}
        return {'backend': 'serial', 'protocol': self.version, 'port': self.port,
                'connected': self.serial is not None and not self.fault, 'fault': self.fault,
                'max_pwm': self.config.pwm, 'pwm_full_scale': PWM_FULL_SCALE,
                'firmware_pwm_max': self.firmware_pwm_max, 'ramp_pwm_per_sec': 0,
                'drive_mode': 'direct_pwm',
                'direction_signs': [DRIVE_POLARITY*(-1 if self.config.invert_left else 1),
                                    DRIVE_POLARITY*(-1 if self.config.invert_right else 1)],
                'servo_max_deg_per_sec': self.config.servo_deg_per_sec,
                'target_pwm': [self.left, self.right], 'applied_pwm': self.feedback.get('PWM'),
                'encoders': self.feedback.get('ENC'), 'servos': joints,
                'servo_reference_memory_error': self.servo_memory.error if self.servo_memory else None}

    def _consume(self, received):
        session, _, op, a, b, _ = received
        if session != self.session:
            return
        if op in ('PWM', 'ENC'):
            self.feedback[op] = [a, b]
        elif op in ('ANGLE', 'AXPOS') and 1 <= a <= 4:
            maximum = 1800 if a < 3 else 3000
            if op == 'ANGLE' and -1 <= b <= maximum:
                self.feedback[(op, a)] = (None if b < 0 else b/10, self.clock())
                if self.servo_memory and b >= 0:
                    self.servo_memory.observe(a, b/10)
            elif op == 'AXPOS' and a >= 3 and 0 <= b <= 1023:
                self.feedback[(op, a)] = (round(b*300/1023, 1), self.clock())
                self.servo_errors.pop(a, None)

    def _read(self):
        value = self.serial.read(1)
        if not value:
            return None
        self._pending.extend(value)
        if len(self._pending) > MAX_FRAME:
            raise MotorError('resposta serial excessiva')
        if not self._pending.endswith(b'\n'):
            return None
        raw = bytes(self._pending)
        self._pending.clear()
        try:
            received = parse_frame(raw, version=self.version)
        except ValueError:
            return None
        self._consume(received)
        return received

    def start(self):
        if self.serial is not None:
            return
        try:
            if self.port == 'auto':
                ports = sorted(Path('/dev/serial/by-id').glob('*'))
                preferred = [p for p in ports if any(s in p.name.lower() for s in ('arduino', 'mega'))]
                ports = preferred or ports
                if len(ports) != 1:
                    raise MotorError('Conecte um único Mega USB ou informe --serial-port /dev/serial/by-id/IDENTIFICADOR_REAL')
                self.port = str(ports[0])
            if self.version == 'RR2':
                self.servo_memory = ServoReferenceMemory(self.port, self.config.servo_limits, clock=self.clock)
            factory = self.factory
            if factory is None:
                try:
                    from serial import Serial
                except ImportError as exc:
                    raise MotorError("Instale o extra motor-control (pyserial) na Pi") from exc
                factory = Serial
            self.serial = factory(self.port, baudrate=115200, timeout=0.01,
                                  write_timeout=self.config.ack_timeout, exclusive=True)
            self.sleep(self.config.reset_delay)
            self.serial.reset_input_buffer()
            self._request("HELLO")
            self.stop()
            if self.version == 'RR2':
                reply = self._request('CAPS')
                if reply[5] != 4:
                    raise MotorError('Atualize o Mega com sketch_TodosServos e rover_integrated.h: '
                                     'é necessário RR2 com capacidades 4 para PWM direto, sem aceleração')
                self.firmware_pwm_max = PWM_FULL_SCALE
                self._refresh_servo_references()
            else:
                self.firmware_pwm_max = 120
                if self.config.pwm > self.firmware_pwm_max:
                    raise MotorError('Firmware legado RR1 limitado a PWM 120; use --motor-pwm 120 ou migre para RR2 atualizado')
        except Exception as exc:
            self._fail(exc)

    def _request(self, operation, a=0, b=0, ttl=0, *, watchdog_retry=False):
        if self.serial is None or self.fault:
            raise MotorError(self.fault or "serial não iniciada")
        try:
            self.sequence += 1
            if self.sequence > 0xFFFFFFFF:
                raise MotorError("sequência esgotada; reinicie o cliente")
            packet = frame(self.session, self.sequence, operation, a, b, ttl, version=self.version)
            if self.serial.write(packet) != len(packet):
                raise MotorError("escrita serial incompleta")
            until = self.clock() + self.config.ack_timeout
            while self.clock() < until:
                received = self._read()
                if received is None:
                    continue
                session, seq, op, code, armed, _ = received
                if session != self.session or seq != self.sequence:
                    continue
                if op not in ('ACK', 'NACK'):
                    continue
                if watchdog_retry and self.version=='RR2' and operation=='WHEELS' and op=='NACK' and code==2 and armed==0:
                    self.armed=False; self.deadline=0; self.left=self.right=0
                    raise WatchdogDisarmed('Mega desarmou a referência anterior pelo watchdog')
                if self.version == 'RR2' and operation in ('SERVO', 'SINIT') and op == 'NACK' and code == 4 and armed == 0:
                    # This firmware response means unavailable position/reference for this joint.
                    # The Mega has stopped outputs; it is still communicating correctly.
                    self.armed = False
                    self.deadline = 0
                    self.left = self.right = 0
                    self.servo_targets.clear()
                    self.servo_errors[a] = f'Servo S{a} sem referência/retorno disponível; tente novamente quando voltar'
                    raise CommandRejected(self.servo_errors[a])
                expected_armed = 1 if operation in ("ARM", "WHEELS") else (int(self.armed) if operation in ('STATE', 'CAPS', 'SRATE', 'RAMP') else 0)
                valid_armed = armed in (0,1) if operation=='STATE' else armed == expected_armed
                if op != "ACK" or code != OPCODES[operation] or not valid_armed:
                    raise MotorError(f"Mega recusou {operation}: {op}/{code}")
                self.armed = bool(armed)
                return received
            raise MotorError("timeout esperando ACK do Mega")
        except (WatchdogDisarmed, CommandRejected):
            raise
        except Exception as exc:
            self._fail(exc)

    def _fail(self, exc):
        self.fault = str(exc)
        self.deadline = 0
        self.left = self.right = 0
        self.armed = False
        self.servo_targets.clear()
        if self.serial is not None:
            try:
                self.serial.write(frame(self.session, min(self.sequence + 1, 0xFFFFFFFF), "DISARM", version=self.version))
            except Exception:
                pass
            try:
                self.serial.close()
            except Exception:
                pass
            self.serial = None
        if self.servo_memory:
            self.servo_memory.flush(force=True)
        raise MotorError(self.fault) from exc

    def _refresh_servo_references(self):
        """Read the reference actually reached by the ramp, never the requested goal."""
        self._request('STATE')
        sequence = self.sequence
        missing = {1, 2}
        until = self.clock() + self.config.ack_timeout
        try:
            while missing and self.clock() < until:
                reply = self._read()
                if reply and reply[0] == self.session and reply[1] == sequence and reply[2] == 'ANGLE':
                    missing.discard(reply[3])
        except Exception as exc:
            self._fail(exc)

    def move(self, action, duration_ms, *, linear_speed_pct=DEFAULT_SPEED_PCT, angular_speed_pct=DEFAULT_SPEED_PCT):
        linear, angular = drive_vector(action, linear_speed_pct=linear_speed_pct, angular_speed_pct=angular_speed_pct)
        # Percentages always refer to the 8-bit PWM scale. An explicit lower
        # --motor-pwm only caps the output; it does not rescale the sliders.
        self.set_wheels(pwm_from_fraction(linear-angular),
                        pwm_from_fraction(linear+angular), duration_ms)

    def set_wheels(self, left, right, duration_ms):
        limit = self.config.pwm
        left = max(-limit, min(limit, int(left)))*DRIVE_POLARITY*(-1 if self.config.invert_left else 1)
        right = max(-limit, min(limit, int(right)))*DRIVE_POLARITY*(-1 if self.config.invert_right else 1)
        self._drive_pwm(left, right, duration_ms)

    def _drive_pwm(self, left, right, duration_ms):
        if self.fault:
            raise MotorError(self.fault)
        expires = self.clock()+min(self.config.lease_ms,duration_ms)/1000
        if not left and not right:
            self.stop()
            return
        # A reversal pauses both sides; forward starts/changes have no acceleration ramp.
        if self.left*left<0 or self.right*right<0:
            self.stop(); self.sleep(.05)
        elif self.armed and self.deadline and self.deadline-self.clock()<=.04:
            self.stop()
        for attempt in range(2):
            if expires-self.clock()<=.04:
                self.stop()
                raise MotionExpired('Referência expirou antes de chegar ao Mega')
            if not self.armed:
                self._request('ARM')
            ttl=int((expires-self.clock())*1000)
            if ttl<=0:
                self.stop()
                raise MotionExpired('Referência expirou durante o rearme')
            self.deadline=expires
            try:
                self._request('WHEELS',left,right,ttl,watchdog_retry=attempt==0)
            except WatchdogDisarmed:
                self.stop()
                continue  # Only the same still-valid command can rearm, once.
            if self.clock()>=expires:
                self.stop()
                raise MotionExpired('Referência expirou durante a confirmação')
            self.left,self.right=left,right
            return
        raise MotorError('Mega não confirmou referência após rearme')

    def stop(self):
        had_servo_motion = bool(self.servo_targets)
        self.deadline = 0
        self.left = self.right = 0
        self._request("DISARM")
        self.servo_targets.clear()
        if self.version == 'RR2' and had_servo_motion:
            self._refresh_servo_references()
            if self.servo_memory:
                self.servo_memory.flush(force=True)

    def servo(self, joint, angle_deg, duration_ms, *, speed_pct=DEFAULT_SPEED_PCT, reference=False):
        if self.version != 'RR2':
            raise CommandRejected('Controle do braço requer firmware integrado RR2')
        low, high = self.config.servo_limits[joint-1]
        if not low <= angle_deg <= high:
            raise CommandRejected('Ângulo fora dos limites configurados para a junta')
        expires = self.clock()+min(duration_ms,self.config.lease_ms)/1000
        if self.armed or self.left or self.right:
            self.stop()
        if not 0 < speed_pct <= 100:
            self.stop()
            return
        if reference:
            self.stop()
            if joint not in (1, 2):
                raise CommandRejected('AX-12 usa a referência lida pela ArbotiX')
            known = self.feedback.get(('ANGLE', joint))
            if known and known[0] is not None:
                raise CommandRejected('Referência já definida; use o movimento gradual da junta')
            if expires-self.clock()<=.04:
                raise MotionExpired('Referência inicial expirou antes do envio')
            self._request('SINIT', joint, round(angle_deg*10))
            self.feedback[('ANGLE', joint)] = (angle_deg, self.clock())
            self.restored_joints.discard(joint)
            if self.servo_memory:
                self.servo_memory.observe(joint, angle_deg)
        else:
            known = self.feedback.get(('ANGLE', joint))
            saved = self.servo_memory.saved(joint) if self.servo_memory else None
            if joint in (1, 2) and (not known or known[0] is None) and saved is not None:
                self.stop()
                if expires-self.clock() <= .04:
                    raise MotionExpired('Comando expirou antes de recuperar a referência salva')
                # Recovery is part of an authorized manual command, never boot/network reconnect.
                self._request('SINIT', joint, round(saved*10))
                self.feedback[('ANGLE', joint)] = (saved, self.clock())
                self.restored_joints.add(joint)
                known = self.feedback[('ANGLE', joint)]
            if not known or known[0] is None:
                raise CommandRejected('Defina a referência de S1/S2 ou aguarde o retorno da ArbotiX em S3/S4')
            self._request('SRATE', joint, max(1, round(self.config.servo_deg_per_sec*speed_pct/10)))
            ttl = int((expires-self.clock())*1000)
            if ttl <= 0:
                self.stop()
                raise MotionExpired('Comando do braço expirou antes do envio')
            self.deadline = expires
            self._request('SERVO', joint, round(angle_deg*10), ttl)
        self.servo_targets[joint] = angle_deg
        self.servo_errors.pop(joint, None)

    def tick(self, current):
        stopped = False
        if self.deadline and current >= self.deadline:
            self.stop()
            stopped = True
        if self.version == 'RR2' and current-self.last_poll >= .5:
            self.last_poll = current
            self._request('STATE')
        if self.version == 'RR2':
            try:
                for _ in range(1024):
                    if not self.serial.in_waiting:
                        break
                    self._read()
            except Exception as exc:
                self._fail(exc)
            if self.servo_memory:
                self.servo_memory.flush()
        return stopped

    def close(self):
        if self.serial is not None:
            try:
                self.stop()
            finally:
                if self.serial is not None:
                    self.serial.close()
                    self.serial = None
                if self.servo_memory:
                    self.servo_memory.flush(force=True)


def configured_motors():
    config = MotorConfig.from_env()
    return SerialMotors(config) if config.backend == "serial" else None
