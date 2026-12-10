"""FSM sem I/O. A ponte serial aplica a decisão e confirma o ACK separadamente."""
from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Optional

from .protocol import DEFAULT_SPEED_PCT, ROVER_ACTIONS, Received, speed_percentages, servo_parameters

ALLOWED_NEXT = {
    "SEGURO_ESPERA": {"BUSCA"},
    "BUSCA": {"APROXIMACAO"},
    "APROXIMACAO": {"AGUARDANDO_PEGA"},
    "AGUARDANDO_PEGA": {"CAPTURA_MANUAL"},
    "CAPTURA_MANUAL": {"RETORNO", "BUSCA"},
    "RETORNO": {"DEPOSITO"},
    "DEPOSITO": {"SEGURO_ESPERA"},
}


@dataclass(frozen=True)
class Decision:
    command_id: str
    accepted: bool
    reason: str
    state: str
    # Importante: "simulated_only" não indica atuação física.
    execution: str = "simulated_only"
    control_target: str = "rover"


class SimulatedController:
    def __init__(self, heartbeat_timeout: float = 4.0):
        self.state = "SEGURO_ESPERA"
        self.last_heartbeat: Optional[float] = None
        self.session_id: Optional[str] = None
        self.heartbeat_timeout = heartbeat_timeout
        self.manual_authorized = False
        self.control_target = "rover"
        self.manual_speeds = {target: {"linear_speed_pct": DEFAULT_SPEED_PCT, "angular_speed_pct": DEFAULT_SPEED_PCT}
                              for target in ("rover", "manipulator")}
        self._ids: OrderedDict[str, None] = OrderedDict()
        self.servo_angles = {1: 90.0, 2: 90.0, 3: 150.0, 4: 150.0}  # simulation references only

    @property
    def selected_speeds(self):
        return self.manual_speeds[self.control_target]

    def heartbeat(self, packet: Received, *, at: Optional[float] = None) -> None:
        next_session = packet.data["session_id"]
        # Reinício do Node-RED = nova sessão. Não retomar estado ativo automaticamente.
        if self.session_id is not None and self.session_id != next_session:
            self.state = "SEGURO_ESPERA"
            self.manual_authorized = False
        self.session_id = next_session
        self.last_heartbeat = time.monotonic() if at is None else at

    def station_ok(self, *, at: Optional[float] = None) -> bool:
        current = time.monotonic() if at is None else at
        return (self.last_heartbeat is not None and
                current - self.last_heartbeat <= self.heartbeat_timeout)

    def watchdog(self, *, at: Optional[float] = None) -> bool:
        """Retorna True apenas quando foi necessário forçar espera segura."""
        if not self.station_ok(at=at) and (self.state != "SEGURO_ESPERA" or self.manual_authorized):
            self.state = "SEGURO_ESPERA"
            self.manual_authorized = False
            return True
        return False

    def approach_completed(self, *, at: Optional[float] = None, enter_manual: bool = False) -> bool:
        """Navigation reports completion; no timer pretends the robot has arrived."""
        if self.state != "APROXIMACAO" or not self.station_ok(at=at):
            return False
        self.state = "CAPTURA_MANUAL" if enter_manual else "AGUARDANDO_PEGA"
        self.manual_authorized = True
        self.control_target = "manipulator"
        return True

    def command(self, packet: Received, *, at: Optional[float] = None) -> Decision:
        data = packet.data
        command_id = data["command_id"]
        if command_id in self._ids:
            return Decision(command_id, False, "duplicate_command", self.state)
        self._ids[command_id] = None
        if len(self._ids) > 200:
            self._ids.popitem(last=False)

        # PARAR e SEGURO_ESPERA são aceitos em qualquer estado, sem necessidade de heartbeat.
        if ((packet.event_type == "mode_command" and data["mode"] == "SEGURO_ESPERA") or
                (packet.event_type == "manual_command" and data["action"] == "PARAR")):
            if (packet.event_type == "manual_command" and not data.get("take_control", False)
                    and self.manual_authorized and self.station_ok(at=at)
                    and self.state in {"CAPTURA_MANUAL", "AGUARDANDO_PEGA"}):
                self.control_target = data.get("target", self.control_target)
                self.manual_speeds[self.control_target] = speed_percentages(data)
                return Decision(command_id, True, "manual_motion_stopped", self.state,
                                control_target=self.control_target)
            self.state = "SEGURO_ESPERA"
            self.manual_authorized = (data.get("take_control", False)
                                      and self.station_ok(at=at))
            self.control_target = data.get("target", self.control_target)
            if packet.event_type == "manual_command":
                self.manual_speeds[self.control_target] = speed_percentages(data)
            return Decision(command_id, True, "safe_state_requested", self.state,
                            control_target=self.control_target)

        if not self.station_ok(at=at):
            return Decision(command_id, False, "station_heartbeat_missing", self.state)

        if packet.event_type == "mode_command":
            next_state = data["mode"]
            if next_state == 'APROXIMACAO':
                return Decision(command_id, False, 'approach_requires_navigation_target', self.state)
            override = data.get("operator_override", False)
            if override and (next_state != "CAPTURA_MANUAL" or self.state != "SEGURO_ESPERA"
                             or not self.manual_authorized):
                return Decision(command_id, False, "manual_override_requires_stop", self.state)
            if not override and next_state not in ALLOWED_NEXT[self.state]:
                return Decision(command_id, False, "invalid_transition", self.state)
            self.state = next_state
            self.manual_authorized = next_state in ("AGUARDANDO_PEGA", "CAPTURA_MANUAL")
            if next_state == "AGUARDANDO_PEGA":
                self.control_target = "manipulator"
            return Decision(command_id, True, "state_transition_simulated", self.state,
                            control_target=self.control_target)

        # A FSM valida permissões; somente o adaptador de hardware pode atuar.
        if self.state != "CAPTURA_MANUAL":
            return Decision(command_id, False, "manual_command_not_allowed_in_state", self.state)
        target = data.get("target", "rover")
        allowed = ({"SUBIR", "DESCER", "ESQUERDA", "DIREITA", "SERVO", "SERVO_REF"} if target == "manipulator"
                   else ROVER_ACTIONS)
        if data.get("take_control", False) or data["action"] not in allowed:
            return Decision(command_id, False, "action_target_mismatch", self.state)
        self.control_target = target
        self.manual_speeds[target] = speed_percentages(data)
        if data['action'] in {'SERVO', 'SERVO_REF'}:
            joint, angle = servo_parameters(data)
            if self.selected_speeds['angular_speed_pct'] > 0:
                self.servo_angles[joint] = angle
        return Decision(command_id, True, "manual_command_received_no_actuation", self.state,
                        control_target=target)
