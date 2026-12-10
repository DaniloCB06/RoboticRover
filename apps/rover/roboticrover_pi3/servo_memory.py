"""Persist commanded S1/S2 references; these are estimates, not position feedback."""
import json
import logging
import math
import os
from pathlib import Path
import tempfile
import time

from .station_clock import station_now

LOG = logging.getLogger('roboticrover.pi3')
DEFAULT_FILE = Path(__file__).resolve().parents[3] / '.runtime/servo-references.json'


class ServoReferenceMemory:
    def __init__(self, port, limits, *, clock=time.monotonic):
        self.path = DEFAULT_FILE
        self.limits, self.clock = limits, clock
        self.joints = {}
        self.dirty = False
        self.last_write = float('-inf')
        self.error = None
        # A ttyACM number can be reused by another board. Bind history to USB identity.
        candidates = sorted(Path('/dev/serial/by-id').glob('*'))
        self.device = next((p.name for p in candidates if p.resolve() == Path(port).resolve()), None)
        if self.device is None:
            self._error('Sem identificador USB estável; referências dos servos não serão recuperadas.')
            return
        try:
            with self.path.open() as source:
                raw = source.read(16385)
            if len(raw) > 16384:
                raise ValueError('arquivo excessivo')
            data = json.loads(raw)
            if not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != 1:
                raise ValueError('versão inválida')
            if data.get('device') != self.device:
                LOG.warning('Histórico de servos pertence a outro Mega; referência inicial necessária.')
                return
            joints = data.get('joints')
            if not isinstance(joints, dict):
                raise ValueError('juntas inválidas')
            for joint in (1, 2):
                entry = joints.get(str(joint))
                if entry is None:
                    continue
                if not isinstance(entry, dict) or not self.valid(joint, entry.get('angle_deg')):
                    raise ValueError('ângulo salvo fora dos limites')
                self.joints[str(joint)] = {'angle_deg': round(entry['angle_deg'], 1),
                                           'updated_at': entry.get('updated_at') if isinstance(entry.get('updated_at'), str) else None}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            self.joints.clear()
            self._error('Não foi possível carregar referências dos servos: ' + str(exc))

    def _error(self, message):
        if self.error != message:
            LOG.warning(message)
        self.error = message

    def valid(self, joint, angle):
        return (joint in (1, 2) and type(angle) in (int, float)
                and self.limits[joint-1][0] <= angle <= self.limits[joint-1][1] and math.isfinite(angle))

    def saved(self, joint):
        return self.joints.get(str(joint), {}).get('angle_deg') if self.device else None

    def observe(self, joint, angle):
        if not self.device or not self.valid(joint, angle):
            return
        angle = round(angle, 1)
        if self.saved(joint) != angle:
            self.joints[str(joint)] = {'angle_deg': angle, 'updated_at': station_now().isoformat(timespec='seconds')}
            self.dirty = True

    def flush(self, *, force=False):
        if not self.device or not self.dirty or (not force and self.clock()-self.last_write < 1):
            return
        self.last_write = self.clock()
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix='.servo-references-', dir=self.path.parent)
            with os.fdopen(descriptor, 'w') as output:
                json.dump({'version': 1, 'device': self.device, 'joints': self.joints}, output, indent=2)
                output.write('\n')
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.path)
            temporary = None
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            self.dirty = False
            self.error = None
        except OSError as exc:
            self._error('Não foi possível salvar referências dos servos: ' + str(exc))
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
