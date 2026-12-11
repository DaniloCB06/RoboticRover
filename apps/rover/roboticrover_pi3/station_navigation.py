"""Navigation decisions from fresh station detections; the Pi authorizes actuation."""
import time

from .navigation import NavigationConfig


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

    def _reset_station_navigation(self):
        # Keep the wire sequence increasing even when a video connection restarts.
        self._nav_frame = None
        self._nav_candidate = None
        self._nav_candidate_count = 0
        self._nav_arrival_at = None
        self._nav_arrival_count = 0

    def _navigation_send(self, action, **fields):
        self._nav_sequence += 1
        return self.navigation_command({'action': action, 'sequence': self._nav_sequence, **fields})

    def _station_navigation_stop(self, reason, now):
        self.navigation_status = reason
        self._nav_arrival_at = None
        self._nav_arrival_count = 0
        self._nav_candidate = None
        self._nav_candidate_count = 0
        if now - self._nav_last_stop >= .25:
            self._navigation_send('stop')
            self._nav_last_stop = now

    def navigation_step(self, now=None):
        now = time.monotonic() if now is None else now
        cfg = self.navigation_config
        if not self.navigation_session or self.mode not in {'BUSCA', 'APROXIMACAO'}:
            self.navigation_status = 'Controle manual' if self.manual_phase() else 'Aguardando busca'
            self._reset_station_navigation()
            return
        if self._nav_session != self.navigation_session:
            self._nav_session = self.navigation_session
            self._nav_sequence = 0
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
        self._nav_frame = result['frame_id']
        tags = [t for t in result['boxes'] if t['id'] not in self.visited_tags]
        if self.mode == 'BUSCA':
            if not tags:
                self._nav_candidate = None
                self._nav_candidate_count = 0
                self.navigation_status = 'Buscando AprilTag não visitada · giro à esquerda'
                self._navigation_send('drive', phase='BUSCA', tag=None,
                                      left_pwm=-cfg.turn_pwm, right_pwm=cfg.turn_pwm,
                                      frame_id=result['frame_id'], observed_at=result['observed_at'])
                return
            nearest = min(tags, key=lambda t: t['distance_m'])
            self._navigation_send('stop')
            self._nav_candidate_count = self._nav_candidate_count + 1 if self._nav_candidate == nearest['id'] else 1
            self._nav_candidate = nearest['id']
            self.navigation_status = f"Confirmando AprilTag {nearest['id']} mais próxima"
            if self._nav_candidate_count >= 2:
                self._navigation_send('target', tag=nearest['id'])
            return
        tag = next((t for t in tags if t['id'] == self.target_tag), None)
        if tag is None:
            self._station_navigation_stop(f'Parado: AprilTag {self.target_tag} fora de visão', now)
            return
        left, right = cfg.wheels(tag)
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
        self.navigation_status = f"Aproximando da AprilTag {tag['id']} · {tag['distance_m'] * 100:.0f} cm estimados"
        self._navigation_send('drive', phase='APROXIMACAO', tag=tag['id'], left_pwm=left, right_pwm=right,
                              frame_id=result['frame_id'], observed_at=result['observed_at'])
