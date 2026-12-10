"""Station UTC anchored to the Pi's monotonic clock, without changing system time."""
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path

_epoch = os.getenv('STATION_CLOCK_EPOCH', '')
_monotonic = os.getenv('STATION_CLOCK_MONOTONIC', '')
_uncertainty = float(os.getenv('STATION_CLOCK_UNCERTAINTY', '0'))
_kind = os.getenv('STATION_CLOCK_KIND', 'monotonic')
supports_raw_clock = hasattr(time, 'CLOCK_MONOTONIC_RAW')
if _kind not in ('raw', 'monotonic') or (_kind == 'raw' and not supports_raw_clock):
    raise ValueError('Relógio monotônico solicitado não está disponível')
if bool(_epoch) != bool(_monotonic):
    raise ValueError('Referência de tempo da estação incompleta')
if not math.isfinite(_uncertainty) or not 0 <= _uncertainty <= .1:
    raise ValueError('Incerteza de sincronização excede 100 ms')
if _epoch:
    _epoch, _monotonic = float(_epoch), float(_monotonic)
    if not math.isfinite(_epoch) or not math.isfinite(_monotonic):
        raise ValueError('Referência de tempo inválida')
    boot = os.getenv('STATION_CLOCK_BOOT_ID', '')
    if boot and Path('/proc/sys/kernel/random/boot_id').read_text().strip() != boot:
        raise ValueError('Pi reiniciou após sincronização; reconecte a estação')


def epoch_seconds():
    ticks = time.clock_gettime(time.CLOCK_MONOTONIC_RAW) if _kind == 'raw' else time.monotonic()
    return _epoch + ticks - _monotonic if _epoch else time.time()


def station_now(*, deadline=False):
    # The upper bound rejects expired commands conservatively, including clock uncertainty.
    return datetime.fromtimestamp(epoch_seconds() + (_uncertainty if deadline else 0), timezone.utc)


def clock_status():
    return {'source': 'station_raw_monotonic_anchor' if _epoch and _kind=='raw' else 'station_monotonic_anchor' if _epoch else 'system',
            'uncertainty_ms': round(_uncertainty*1000, 2)}
