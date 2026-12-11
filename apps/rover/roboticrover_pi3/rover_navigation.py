"""Authorize short station navigation commands and confirm stopped arrivals on the Pi."""
import json
import os
from pathlib import Path
import uuid
import time
import math
import logging
from datetime import timedelta

from .motors import MotorError, MotionExpired
from .navigation import AUTONOMOUS_IGNORED_TAGS, NavigationConfig
from .protocol import parse_time
from .station_clock import station_now
from .search_pose import SearchPose

STATION_NAVIGATION_SUPPORTED = True
SEARCH_POSE_SUPPORTED = True
NAVIGATION_CONTROLS_REVISION = 4


class RoverNavigation(SearchPose):
    def _init_navigation(self):
        self.visits_path = Path(os.getenv("ROVER_VISITED_TAGS_FILE", ".runtime/visited-tags.json"))
        self.visited_tags = set()
        if self.visits_path.exists():
            values = json.loads(self.visits_path.read_text())
            if not isinstance(values, list) or any(type(value) is not int or not 0 <= value <= 65535 for value in values):
                raise ValueError("Arquivo de AprilTags visitadas inválido")
            self.visited_tags = set(values)
        self.navigation_session = None
        self.target_tag = None
        self.navigation_config = NavigationConfig.from_env()
        self._navigation_sequence = 0
        self._navigation_frame = 0
        self._navigation_deadline = 0.0
        self._navigation_stopped_at = time.monotonic()
        self.navigation_error = None
        self.arrival_confirmed = False
        self.arrival_distance_m = None
        self._last_navigation_ack = float('-inf')
        self._init_search_pose()

    def _run_apriltag_step(self, current):
        """Pi watchdog only. All image inference and steering run on the station."""
        if self._navigation_deadline and (current >= self._navigation_deadline
                or self.controller.state not in {'BUSCA', 'APROXIMACAO'}
                or not self.controller.station_ok(at=current)):
            try:
                self._navigation_stop()
            except MotorError as exc:
                self._motor_fault(exc)

    def _save_visits(self, values):
        self.visits_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.visits_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(sorted(values)) + "\n")
        temporary.replace(self.visits_path)
        self.visited_tags = set(values)

    def _navigation_fields(self):
        return {"visited_tags": sorted(self.visited_tags), "target_tag": self.target_tag,
                "navigation_session": self.navigation_session, "navigation_implemented": True,
                "navigation_stop_distance_m": self.navigation_config.stop_distance_m,
                "navigation_error": self.navigation_error, "arrival_confirmed": self.arrival_confirmed,
                "arrival_distance_m": self.arrival_distance_m,
                **self._search_pose_fields()}

    def _navigation_stop(self):
        self._navigation_deadline = 0.0
        self._stop_motors()
        if self.motors is not None and self.motors.fault:
            raise MotorError(self.motors.fault)
        if self._navigation_stopped_at is None:
            self._navigation_stopped_at = time.monotonic()

    def _prepare_navigation(self, packet):
        if self.controller.state != 'BUSCA':
            self._cancel_search_pose()
        if packet.event_type == 'mode_command' or packet.data.get('action') == 'PARAR':
            self._navigation_deadline = 0.0
            self._navigation_stopped_at = time.monotonic()
        if packet.event_type == "mode_command" and packet.data["mode"] == "BUSCA":
            self.navigation_session = uuid.uuid4().hex
            self.target_tag = None
            self._navigation_sequence = 0
            self._navigation_frame = 0
            self.navigation_error = None
            self.arrival_confirmed = False
            self.arrival_distance_m = None
            self._begin_search_pose()

    def complete_approach(self, tag, search_id, *, distance_m=None):
        """Confirm arrival after stopping; persist the visit before granting manual control."""
        with self._lock:
            if tag in AUTONOMOUS_IGNORED_TAGS:
                raise ValueError('navigation_tag_ignored')
            if (type(distance_m) not in (int, float) or not math.isfinite(distance_m)
                    or not 0 < distance_m <= self.navigation_config.stop_distance_m):
                raise ValueError('arrival_distance_not_reached')
            if (search_id != self.navigation_session or tag != self.target_tag
                    or type(tag) is not int or not 0 <= tag <= 65535
                    or self.controller.state != "APROXIMACAO" or not self.controller.station_ok()
                    or tag in self.visited_tags):
                raise ValueError("arrival_target_or_state_mismatch")
            self._navigation_stop()
            self._save_visits(self.visited_tags | {tag})
            if not self.controller.approach_completed(enter_manual=True):
                raise ValueError("arrival_not_authorized")
            self.arrival_confirmed = True
            self.arrival_distance_m = distance_m
            self._publish("rover/estado", "state", {"state": self.controller.state,
                          "reason": "approach_completed"}, simulated=self.motors is None)

    def _navigation_drive(self, packet):
        data, cfg = packet.data, self.navigation_config
        if self.search_pose_status != 'ready':
            raise ValueError('search_pose_not_ready')
        if self.controller.state not in {'BUSCA', 'APROXIMACAO'} or data['phase'] != self.controller.state:
            raise ValueError('navigation_phase_mismatch')
        left, right = data['left_pwm'], data['right_pwm']
        if max(abs(left), abs(right)) > max(data['linear_pwm'], data['angular_pwm']):
            raise ValueError('navigation_pwm_limit')
        if self.controller.state == 'BUSCA':
            if data.get('tag') is not None or left != -right or not -data['angular_pwm'] <= left <= 0:
                raise ValueError('search_requires_left_rotation')
        elif data.get('tag') != self.target_tag or self.target_tag in self.visited_tags or (left < 0 and right < 0):
            raise ValueError('navigation_target_mismatch')
        now = station_now(deadline=True)
        remaining = min(data['duration_ms'], cfg.lease_ms,
                        int((parse_time(data['expires_at']) - now).total_seconds() * 1000),
                        int((packet.issued_at + timedelta(milliseconds=data['duration_ms']) - now).total_seconds() * 1000),
                        int((parse_time(data['observed_at']) + timedelta(seconds=cfg.frame_age_s) - now).total_seconds() * 1000))
        if remaining <= 40:
            raise ValueError('navigation_reference_expired')
        if not left and not right:
            self._navigation_stop()
            return
        self._navigation_stopped_at = None
        self._navigation_deadline = time.monotonic() + remaining / 1000
        if self.motors is not None:
            self.motors.set_wheels(left, right, remaining)

    def _handle_navigation(self, packet):
        data, accepted, reason = packet.data, False, 'mission_event_rejected'
        action, tag = data['action'], data.get('tag')
        previous = self.controller.state
        try:
            if action in {'target', 'drive', 'arrived'} and tag in AUTONOMOUS_IGNORED_TAGS:
                raise ValueError('navigation_tag_ignored')
            if packet.source != os.getenv('NAVIGATION_SOURCE', 'station-navigation'):
                raise ValueError('navigation_source_rejected')
            if packet.simulated and self.motors is not None:
                raise ValueError('simulated_navigation_rejected')
            if action != 'stop' and not self.controller.station_ok():
                raise ValueError('station_heartbeat_missing')
            if action == 'reset_visits':
                if self.controller.state != 'SEGURO_ESPERA':
                    raise ValueError('reset_visits_requires_wait')
                self._navigation_stop()
                self._save_visits(set())
            else:
                if data['search_id'] != self.navigation_session:
                    raise ValueError('navigation_session_mismatch')
                if action in {'drive', 'target'} and self.search_pose_status != 'ready':
                    raise ValueError('search_pose_not_ready')
                # Delayed autonomous commands must not stop an operator's new manual move.
                if action in {'drive', 'stop', 'target'} and self.controller.state not in {'BUSCA', 'APROXIMACAO'}:
                    raise ValueError('navigation_not_active')
                if (action == 'arrived' and self.controller.state != 'APROXIMACAO'
                        and not (self.controller.state == 'CAPTURA_MANUAL'
                                 and tag == self.target_tag and tag in self.visited_tags)):
                    raise ValueError('arrival_not_active')
                if data['sequence'] <= self._navigation_sequence:
                    raise ValueError('navigation_sequence_replayed')
                self._navigation_sequence = data['sequence']
                if action in {'drive', 'arrived'}:
                    if data['frame_id'] <= self._navigation_frame:
                        raise ValueError('navigation_frame_replayed')
                    self._navigation_frame = data['frame_id']
                if action == 'stop':
                    if self.controller.state not in {'BUSCA', 'APROXIMACAO'}:
                        raise ValueError('navigation_not_active')
                    self._navigation_stop()
                    if self.search_pose_status == 'positioning':
                        self._abort_search_pose('Preparação interrompida por comando de parada')
                elif action == 'drive':
                    try:
                        self._navigation_drive(packet)
                    except (ValueError, MotionExpired):
                        self._navigation_stop()
                        raise
                elif action == 'target':
                    duplicate = self.controller.state == 'APROXIMACAO' and tag == self.target_tag
                    if not duplicate and (self.controller.state != 'BUSCA' or tag in self.visited_tags):
                        raise ValueError('tag_already_visited_or_target_locked')
                    self._navigation_stop()
                    self.target_tag = tag
                    self.controller.state = 'APROXIMACAO'
                    self.controller.manual_authorized = False
                elif (self.controller.state == 'CAPTURA_MANUAL' and tag == self.target_tag
                      and tag in self.visited_tags):
                    pass  # Arrival retry after the state confirmation was lost.
                else:
                    if data['distance_m'] > self.navigation_config.stop_distance_m:
                        raise ValueError('arrival_distance_not_reached')
                    if (self._navigation_stopped_at is None
                            or time.monotonic() - self._navigation_stopped_at < .20):
                        self._navigation_stop()
                        raise ValueError('arrival_requires_stopped_confirmation')
                    self.complete_approach(tag, data['search_id'], distance_m=data['distance_m'])
            accepted, reason = True, 'mission_' + action
        except MotionExpired:
            reason = 'navigation_reference_expired'
        except MotorError as exc:
            self._motor_fault(exc)
            reason = 'motor_serial_fault'
        except (OSError, ValueError) as exc:
            reason = str(exc)
            if isinstance(exc, OSError):
                self._stop_motors()
                self.controller.state = 'SEGURO_ESPERA'
                self.controller.manual_authorized = False
        # Periodic execution ACKs expose rejected/expired steering without a state flood.
        if action != 'stop' or not accepted or time.monotonic() - self._last_navigation_ack >= .5:
            self._navigation_ack(data, accepted, reason)
        if previous != self.controller.state or accepted and action in {'target', 'arrived', 'reset_visits'}:
            self._publish('rover/estado', 'state', {'state': self.controller.state, 'reason': reason},
                          simulated=self.motors is None)

    def _navigation_ack(self, data, accepted, reason):
        self._last_navigation_ack = time.monotonic()
        logging.getLogger('roboticrover.pi3').log(logging.INFO if accepted else logging.WARNING,
            'Navegação %s seq=%s aceita=%s estado=%s PWM=%s/%s motivo=%s distância=%s',
            data.get('action'), data.get('sequence'), accepted, self.controller.state,
            data.get('left_pwm'), data.get('right_pwm'), reason, data.get('distance_m'))
        self._publish('rover/cmd/ack', 'ack', {'command_id': data.get('command_id'), 'accepted': accepted,
            'reason': reason, 'state': self.controller.state,
            'execution': ('mega_accepted' if self.motors else 'simulated_only') if accepted else 'not_dispatched',
            'navigation': True, 'search_id': data.get('search_id'), 'sequence': data.get('sequence'),
            'action': data.get('action'), 'frame_id': data.get('frame_id'),
            'requested_pwm': [data.get('left_pwm'), data.get('right_pwm')]}, simulated=self.motors is None)
