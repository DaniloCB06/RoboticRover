"""Contratos MQTT v1 para a estação e o Rover. Não controla hardware."""
from __future__ import annotations

import json
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from .station_clock import station_now
from .navigation import NAVIGATION_OBSERVATION_MAX_AGE

VERSION = "1.0"
MAX_PAYLOAD_BYTES = 4096
MODES = frozenset({
    "SEGURO_ESPERA", "BUSCA", "APROXIMACAO", "AGUARDANDO_PEGA",
    "CAPTURA_MANUAL", "RETORNO", "DEPOSITO",
})
ROVER_ACTIONS = frozenset({"AVANCAR", "RECUAR", "ESQUERDA", "DIREITA",
                           "AVANCAR_ESQUERDA", "AVANCAR_DIREITA", "RECUAR_ESQUERDA", "RECUAR_DIREITA"})
MANUAL_ACTIONS = ROVER_ACTIONS | {"PARAR", "SUBIR", "DESCER", "SERVO", "SERVO_REF"}
DEFAULT_SPEED_PCT = 40
DRIVE_VECTORS = {
    "AVANCAR": (1, 0), "RECUAR": (-1, 0), "ESQUERDA": (0, 1), "DIREITA": (0, -1),
    "AVANCAR_ESQUERDA": (.75, .25), "AVANCAR_DIREITA": (.75, -.25),
    "RECUAR_ESQUERDA": (-.75, -.25), "RECUAR_DIREITA": (-.75, .25),
}
TOPICS = {
    "rover/cmd/modo": "mode_command",
    "rover/cmd/manual": "manual_command",
    "rover/cmd/navigation": "navigation_command",
    "station/heartbeat": "heartbeat",
}


class CommandExpired(ValueError):
    def __init__(self, command_id, source, data=None, reason='command_expired_before_rover'):
        super().__init__('comando expirado ou TTL excessivo')
        self.command_id, self.source = command_id, source
        self.data, self.reason = data or {}, reason


def speed_percentages(data):
    result = {}
    for key in ("linear_speed_pct", "angular_speed_pct"):
        value = data.get(key, DEFAULT_SPEED_PCT)
        if type(value) is not int or not 0 <= value <= 100:
            raise ValueError(f"{key} deve ser um inteiro de 0 a 100")
        result[key] = value
    return result


def servo_parameters(data):
    joint, angle = data.get('servo_id'), data.get('angle_deg')
    if type(joint) is not int or not 1 <= joint <= 4:
        raise ValueError('servo_id deve ser 1..4')
    maximum = 180 if joint <= 2 else 300
    if type(angle) not in (int, float) or not math.isfinite(angle) or not 0 <= angle <= maximum:
        raise ValueError('angle_deg fora da faixa da junta')
    if data['action'] == 'SERVO_REF' and joint > 2:
        raise ValueError('AX-12 usa posição medida pela ArbotiX')
    return joint, round(angle, 1)


def drive_vector(action, *, linear_speed_pct=DEFAULT_SPEED_PCT, angular_speed_pct=DEFAULT_SPEED_PCT):
    speeds = speed_percentages({"linear_speed_pct": linear_speed_pct, "angular_speed_pct": angular_speed_pct})
    linear, angular = DRIVE_VECTORS[action]
    return linear * speeds["linear_speed_pct"] / 100, angular * speeds["angular_speed_pct"] / 100


def now_iso() -> str:
    return station_now().isoformat(timespec="milliseconds")


def envelope(event_type: str, data: Dict[str, Any], simulated: bool, source: str = "raspberry-pi3") -> str:
    return json.dumps({
        "version": VERSION,
        "timestamp": now_iso(),
        "source": source,
        "simulated": simulated,
        "type": event_type,
        "data": data,
    }, separators=(",", ":"), ensure_ascii=False)


def parse_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp deve ser string ISO 8601")
    try:
        normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
        date = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("timestamp ISO 8601 inválido") from exc
    if date.tzinfo is None:
        raise ValueError("timestamp sem fuso horário")
    return date.astimezone(timezone.utc)


@dataclass(frozen=True)
class Received:
    topic: str
    event_type: str
    data: Dict[str, Any]
    simulated: bool
    source: str
    issued_at: Optional[datetime] = None


def read_packet(topic: str, payload: bytes, *, received_at: Optional[datetime] = None) -> Received:
    """Valida envelope, tipo/tópico e prazo. Falha fechada."""
    if topic not in TOPICS:
        raise ValueError("tópico desconhecido")
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError("payload acima do tamanho permitido")
    try:
        obj = json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("JSON inválido") from exc
    if not isinstance(obj, dict):
        raise ValueError("envelope deve ser objeto JSON")
    if obj.get("version") != VERSION or obj.get("type") != TOPICS[topic]:
        raise ValueError("versão/tipo não confere com tópico")
    if not isinstance(obj.get("source"), str) or not obj["source"].strip():
        raise ValueError("source inválido")
    if not isinstance(obj.get("simulated"), bool):
        raise ValueError("simulated deve ser booleano")
    data = obj.get("data")
    if not isinstance(data, dict):
        raise ValueError("data inválida")
    current = received_at or station_now(deadline=True)
    timestamp = parse_time(obj.get("timestamp"))
    # Rejeita replay grosseiro e relógio dessincronizado.
    age = (current - timestamp).total_seconds()
    if not (-5 <= age <= 10):
        raise ValueError("timestamp fora da janela de 10 s")
    if topic.startswith("rover/cmd/"):
        command_id = data.get("command_id")
        try:
            if not isinstance(command_id, str):
                raise ValueError
            parsed_id = uuid.UUID(command_id)
            if str(parsed_id) != command_id.lower():
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise ValueError("command_id UUID inválido") from exc
        expiry = parse_time(data.get("expires_at"))
        seconds = (expiry - current).total_seconds()
        if seconds <= 0 or seconds > 10:
            raise CommandExpired(command_id, obj['source'], data)
        if topic == "rover/cmd/modo":
            if not isinstance(data.get("mode"), str) or data["mode"] not in MODES:
                raise ValueError("modo desconhecido")
            if "operator_override" in data and not isinstance(data["operator_override"], bool):
                raise ValueError("operator_override deve ser booleano")
        elif topic == "rover/cmd/navigation":
            action = data.get("action")
            if action not in {"target", "arrived", "reset_visits", "drive", "stop"}:
                raise ValueError("evento de navegação inválido")
            if not isinstance(data.get("search_id"), str) or not data["search_id"]:
                raise ValueError("sessão de busca ausente")
            tag = data.get("tag")
            if tag is not None and (type(tag) is not int or not 0 <= tag <= 65535):
                raise ValueError("AprilTag inválida")
            if action in {"target", "arrived"} and tag is None:
                raise ValueError("AprilTag obrigatória")
            if type(data.get("duration_ms")) is not int or not 0 < data["duration_ms"] <= 300:
                raise ValueError("prazo de navegação inválido")
            if action != 'reset_visits' and (type(data.get('sequence')) is not int or data['sequence'] <= 0):
                raise ValueError('sequência de navegação inválida')
            if action in {'drive', 'arrived'}:
                if type(data.get('frame_id')) is not int or data['frame_id'] <= 0:
                    raise ValueError('quadro de navegação inválido')
                observed = parse_time(data.get('observed_at'))
                if not 0 <= (current - observed).total_seconds() <= NAVIGATION_OBSERVATION_MAX_AGE:
                    raise CommandExpired(command_id, obj['source'], data, 'navigation_observation_expired')
            if action == 'drive':
                if data.get('phase') not in {'BUSCA', 'APROXIMACAO'}:
                    raise ValueError('fase de navegação inválida')
                if any(type(data.get(k)) is not int or not -255 <= data[k] <= 255
                       for k in ('left_pwm', 'right_pwm')):
                    raise ValueError('PWM de navegação inválido')
                if any(type(data.get(k)) is not int or not 0 <= data[k] <= 255
                       for k in ('linear_pwm', 'angular_pwm')):
                    raise ValueError('PWM selecionado da navegação inválido')
            if action == 'arrived' and (type(data.get('distance_m')) not in (int, float)
                    or not math.isfinite(data['distance_m']) or data['distance_m'] <= 0):
                raise ValueError('distância de chegada inválida')
        else:
            speed_percentages(data)
            if data.get("target", "rover") not in ("rover", "manipulator"):
                raise ValueError("target inválido")
            if "take_control" in data and not isinstance(data["take_control"], bool):
                raise ValueError("take_control deve ser booleano")
            if not isinstance(data.get("action"), str) or data["action"] not in MANUAL_ACTIONS:
                raise ValueError("ação desconhecida")
            if data['action'] in {'SERVO', 'SERVO_REF'}:
                if data.get('target') != 'manipulator':
                    raise ValueError('Comando de servo exige target manipulator')
                servo_parameters(data)
            if isinstance(data.get("duration_ms"), bool) or not isinstance(data.get("duration_ms"), int) or not (0 < data["duration_ms"] <= 1000):
                raise ValueError("duration_ms fora de faixa")
    else:
        if data.get("online") is not True or not isinstance(data.get("session_id"), str) or not data["session_id"]:
            raise ValueError("heartbeat inválido")
    return Received(topic, obj["type"], data, obj["simulated"], obj["source"], timestamp)
