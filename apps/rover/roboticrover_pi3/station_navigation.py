"""Navigation decisions from fresh station detections; the Pi authorizes actuation."""
import time
import json
import logging
import os
from pathlib import Path

from .navigation import AUTONOMOUS_IGNORED_TAGS, NavigationConfig


class StationNavigation:
    def _init_station_navigation(self):
        self.navigation_config = NavigationConfig.from_env()
        self._nav_session = None
        self._nav_sequence = 0
        self._nav_frame = None
        self._nav_candidate = None
        self._nav_candidate_count = 0
        self._nav_arrival_at = None
        self._nav_arrival_count = 0
        self._nav_last_stop = float('-inf')
        self.navigation_status = 'Aguardando busca'
        self.navigation_controls_path = Path(os.getenv('STATION_NAVIGATION_CONTROLS_FILE', '.runtime/navigation-controls.json'))
        self.navigation_linear_pwm = self.navigation_config.max_pwm
        self.navigation_angular_pwm = self.navigation_config.turn_pwm
        self._nav_ack_sequence = 0
        self._nav_ack_error = None
        self.navigation_last_ack = None
        self._nav_pending_drive = None
        self._nav_last_drive_at = float('-inf')
        self._nav_drive_active = False
        self._nav_pending_target = None
        self._nav_last_target = (None, float('-inf'))
        self._nav_last_arrival_at = float('-inf')
        try:
            controls = json.loads(self.navigation_controls_path.read_text())
            self._validate_navigation_controls(controls['linear_pwm'], controls['angular_pwm'])
            self.navigation_linear_pwm = controls['linear_pwm']
            self.navigation_angular_pwm = controls['angular_pwm']
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).warning('Velocidades automáticas salvas inválidas; usando os padrões configurados')

    @staticmethod
    def _validate_navigation_controls(linear, angular):
        if any(type(v) is not int or not 0 <= v <= 255 for v in (linear, angular)):
            raise ValueError('PWM linear e angular devem ser inteiros de 0 a 255')

    def configure_navigation(self, linear, angular):
        self._validate_navigation_controls(linear, angular)
        with self.lock:
            self.navigation_controls_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.navigation_controls_path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'linear_pwm': linear, 'angular_pwm': angular}) + '\n')
            temporary.replace(self.navigation_controls_path)
            self.navigation_linear_pwm, self.navigation_angular_pwm = linear, angular
        return self.status()

    def apply_navigation_ack(self, data):
        if not data.get('navigation') or data.get('search_id') != self.navigation_session:
            return
        sequence = data.get('sequence')
        if self._nav_pending_drive is not None and sequence == self._nav_pending_drive[0]:
            self._nav_pending_drive = None
        if type(sequence) is not int or sequence < self._nav_ack_sequence:
            return
        self._nav_ack_sequence = sequence
        self.navigation_last_ack = {k: data.get(k) for k in ('accepted', 'reason', 'action', 'sequence', 'requested_pwm')}
        if not data.get('accepted'):
            self._nav_ack_error = data.get('reason')
        elif data.get('action') != 'stop':
            self._nav_ack_error = None
        if data.get('action') == 'target' and not data.get('accepted'):
            self._nav_pending_target = None

    def _reset_station_navigation(self):
        # Keep the wire sequence increasing even when a video connection restarts.
        self._nav_frame = None
        self._nav_candidate = None
        self._nav_candidate_count = 0
        self._nav_arrival_at = None
        self._nav_arrival_count = 0

    def _navigation_send(self, action, **fields):
        now = time.monotonic()
        if action == 'stop':
            if not self._nav_drive_active and now - self._nav_last_stop < 1.0:
                return False
            self._nav_last_stop = now
            self._nav_drive_active = False
        if action == 'target':
            if self._nav_last_target[0] == fields.get('tag') and now - self._nav_last_target[1] < .5:
                return False
            self._nav_last_target = (fields.get('tag'), now)
        if action == 'arrived':
            if now - self._nav_last_arrival_at < .5:
                return False
            self._nav_last_arrival_at = now
        if action == 'drive':
            if self._nav_pending_drive is not None:
                if now - self._nav_pending_drive[1] < .6:
                    self.navigation_status = 'Aguardando confirmação do movimento automático na Pi'
                    return False
                self._nav_pending_drive = None
            if now - self._nav_last_drive_at < .10:
                return False
        elif action in {'stop', 'target', 'arrived'}:
            self._nav_pending_drive = None
        self._nav_sequence += 1
        if action == 'drive':
            fields.update(linear_pwm=self.navigation_linear_pwm, angular_pwm=self.navigation_angular_pwm)
            self._nav_pending_drive = (self._nav_sequence, now)
            self._nav_last_drive_at = now
            self._nav_drive_active = bool(fields.get('left_pwm') or fields.get('right_pwm'))
        sent = self.navigation_command({'action': action, 'sequence': self._nav_sequence, **fields})
        if not sent and action == 'drive':
            self._nav_pending_drive = None
        return bool(sent)

    def _station_navigation_stop(self, reason, now):
        self.navigation_status = reason
        self._nav_arrival_at = None
        self._nav_arrival_count = 0
        self._nav_candidate = None
        self._nav_candidate_count = 0
        self._navigation_send('stop')

    def navigation_step(self, now=None):
        now = time.monotonic() if now is None else now
        cfg = self.navigation_config
        if not self.navigation_session or self.mode not in {'BUSCA', 'APROXIMACAO'}:
            self._nav_pending_drive = None
            self._nav_pending_target = None
            self._nav_drive_active = False
            self.navigation_status = 'Controle manual' if self.manual_phase() else 'Aguardando busca'
            self._reset_station_navigation()
            return
        if self._nav_session != self.navigation_session:
            self._nav_session = self.navigation_session
            self._nav_sequence = 0
            self._nav_ack_sequence = 0
            self._nav_ack_error = None
            self.navigation_last_ack = None
            self._nav_pending_drive = None
            self._nav_pending_target = None
            self._nav_drive_active = False
            self._nav_last_target = (None, float('-inf'))
            self._nav_last_arrival_at = float('-inf')
            self._reset_station_navigation()
        if self.mode == 'BUSCA' and self.search_pose_status != 'ready':
            # A navigation STOP would cancel the servo lease, so send nothing here.
            self._reset_station_navigation()
            name = {1: 'Punho · 132,6°', 3: 'Ombro · 233,7°', 4: 'Base · 239,3°'}.get(self.search_pose_joint, 'braço')
            self.navigation_status = ('Posicionando ' + name + ' antes da busca' if self.search_pose_status == 'positioning'
                                      else self.search_pose_error or 'Aguardando preparação do braço')
            return
        result = self.tag_result
        if (not self.apriltag_allowed() or not self.mqtt.is_connected() or self.apriltag_error
                or not result or not self.latest
                or now - result['received_at'] > cfg.frame_age_s
                or now - self.latest[1] > cfg.frame_age_s):
            self._station_navigation_stop('Parado: aguardando imagem e detecção recentes', now)
            return
        if self._nav_frame == result['frame_id']:
            return  # A repeated detection must never renew a movement lease.
        previous_frame = self._nav_frame
        self._nav_frame = result['frame_id']
        tags = [t for t in result['boxes']
                if t['id'] not in AUTONOMOUS_IGNORED_TAGS and t['id'] not in self.visited_tags]
        if self.mode == 'BUSCA':
            if self._nav_pending_target is not None:
                self.navigation_status = f'Aguardando confirmação do alvo AprilTag {self._nav_pending_target}'
                self._navigation_send('target', tag=self._nav_pending_target)
                return
            if not tags:
                self._nav_candidate = None
                self._nav_candidate_count = 0
                self.navigation_status = ('Buscando AprilTag · giro à esquerda · PWM ' + str(self.navigation_angular_pwm)
                                          if self.navigation_angular_pwm else 'Busca pausada · PWM angular 0')
                sent = self._navigation_send('drive', phase='BUSCA', tag=None,
                                      left_pwm=-self.navigation_angular_pwm, right_pwm=self.navigation_angular_pwm,
                                      frame_id=result['frame_id'], observed_at=result['observed_at'])
                if not sent:
                    self._nav_frame = previous_frame
                return
            nearest = min(tags, key=lambda t: t['distance_m'])
            self._navigation_send('stop')
            self._nav_candidate_count = self._nav_candidate_count + 1 if self._nav_candidate == nearest['id'] else 1
            self._nav_candidate = nearest['id']
            self.navigation_status = f"Confirmando AprilTag {nearest['id']} mais próxima"
            if self._nav_candidate_count >= 2:
                if self._navigation_send('target', tag=nearest['id']):
                    self._nav_pending_target = nearest['id']
            return
        self._nav_pending_target = None
        tag = next((t for t in tags if t['id'] == self.target_tag), None)
        if tag is None:
            self._station_navigation_stop(f'Parado: AprilTag {self.target_tag} fora de visão', now)
            return
        left, right = cfg.wheels(tag, linear_pwm=self.navigation_linear_pwm, angular_pwm=self.navigation_angular_pwm)
        if tag['distance_m'] <= cfg.stop_distance_m:
            self._navigation_send('stop')
            if self._nav_arrival_at is None:
                self._nav_arrival_at = now
            self._nav_arrival_count += 1
            self.navigation_status = f"Confirmando chegada · {tag['distance_m'] * 100:.0f} cm estimados"
            if self._nav_arrival_count >= 3 and now - self._nav_arrival_at >= cfg.arrival_hold_s:
                self._navigation_send('arrived', tag=tag['id'], distance_m=tag['distance_m'],
                                      frame_id=result['frame_id'], observed_at=result['observed_at'])
            return
        self._nav_arrival_at = None
        self._nav_arrival_count = 0
        self.navigation_status = (f"Aproximando da AprilTag {tag['id']} · {tag['distance_m'] * 100:.0f} cm estimados"
                                  if self.navigation_linear_pwm else 'Avanço pausado · PWM linear 0')
        sent = self._navigation_send('drive', phase='APROXIMACAO', tag=tag['id'], left_pwm=left, right_pwm=right,
                              frame_id=result['frame_id'], observed_at=result['observed_at'])
        if not sent:
            self._nav_frame = previous_frame
