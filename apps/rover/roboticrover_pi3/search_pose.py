"""Position three joints before authorizing search steering; wheels stay disarmed."""
import time

from .motors import CommandRejected, MotionExpired, MotorError

SEARCH_POSE = ((1, 132.6), (3, 233.7), (4, 239.3))
JOINT_NAMES = {1: 'Punho', 3: 'Ombro', 4: 'Base'}


class SearchPose:
    def _init_search_pose(self):
        self.search_pose_status = 'idle'
        self.search_pose_error = None
        self._pose_index = 0
        self._pose_started = 0.0
        self._pose_last_sent = float('-inf')
        self._pose_settled_at = None
        self._pose_last_feedback = None
        self._pose_confirmations = 0

    def _search_pose_fields(self):
        joint = SEARCH_POSE[self._pose_index][0] if self.search_pose_status == 'positioning' else None
        return {'search_pose_status': self.search_pose_status,
                'search_pose_joint': joint, 'search_pose_error': self.search_pose_error,
                'search_pose_targets': {str(j): angle for j, angle in SEARCH_POSE}}

    def _cancel_search_pose(self, status='cancelled', error=None):
        if self.search_pose_status == 'positioning':
            self.search_pose_status = status
            self.search_pose_error = error

    def _begin_search_pose(self):
        self._init_search_pose()
        self.search_pose_status = 'positioning'
        self._pose_started = time.monotonic()
        for joint, target in SEARCH_POSE:
            low, high = self.motion_config.servo_limits[joint - 1]
            if not low <= target <= high:
                self._abort_search_pose(f'{JOINT_NAMES[joint]}: alvo {target}° fora dos limites configurados')
                return
        if self.motion_config.firmware != 'integrated':
            self._abort_search_pose('A preparação do braço exige firmware integrado RR2')

    def _abort_search_pose(self, reason):
        self.search_pose_status = 'failed'
        self.search_pose_error = reason
        self.navigation_error = 'Preparação da busca interrompida: ' + reason
        self._navigation_deadline = 0.0
        self._stop_motors()
        self.controller.manual_authorized = self.controller.station_ok()
        self.controller.state = 'SEGURO_ESPERA'
        self._publish('rover/log', 'log', {'level': 'WARNING',
            'message': 'Preparação da busca interrompida: ' + reason}, simulated=self.motors is None)
        self._publish('rover/estado', 'state', {'state': self.controller.state,
            'reason': 'search_pose_failed'}, simulated=self.motors is None)

    def _run_search_pose(self, current):
        if self.search_pose_status != 'positioning':
            return
        if self.controller.state != 'BUSCA' or not self.controller.station_ok(at=current):
            self._cancel_search_pose()
            self._stop_motors()
            return
        joint, target = SEARCH_POSE[self._pose_index]
        if current - self._pose_started > 20:
            self._abort_search_pose(f'{JOINT_NAMES[joint]} não confirmou posição em 20 segundos')
            return
        if self.motors is None:
            self.controller.servo_angles[joint] = target
            self._advance_search_pose(current)
            return
        if self.motors.serial is None or self.motors.fault:
            self._abort_search_pose('Mega indisponível; selecione BUSCA novamente após recuperar a conexão')
            return
        motors = self.motors
        reference = motors.feedback.get(('ANGLE', joint))
        measured = motors.feedback.get(('AXPOS', joint)) if joint > 2 else reference
        # AX-12 requires actual feedback. Punho only has a commanded reference.
        fresh = bool(measured and measured[0] is not None and current - measured[1] < 1.5)
        at_target = fresh and abs(measured[0] - target) <= (1.0 if joint > 2 else .15)
        if at_target:
            if measured[1] != self._pose_last_feedback:
                self._pose_last_feedback = measured[1]
                self._pose_confirmations += 1
            if self._pose_settled_at is None:
                self._pose_settled_at = current
            if self._pose_confirmations >= 2 and current - self._pose_settled_at >= .30:
                try:
                    self._navigation_stop()
                    self._advance_search_pose(current)
                except MotorError as exc:
                    self._motor_fault(exc)
                return
        else:
            self._pose_settled_at = None
            self._pose_confirmations = 0
            self._pose_last_feedback = None
        if current - self._pose_last_sent < .10:
            return
        if joint > 2 and (not fresh or not reference or reference[0] is None):
            return  # STATE polling continues without blocking the MQTT thread.
        try:
            initialize = (joint == 1 and (not reference or reference[0] is None)
                          and (motors.servo_memory is None or motors.servo_memory.saved(joint) is None))
            motors.servo(joint, target, 300, speed_pct=40, reference=initialize)
            self._pose_last_sent = current
        except MotionExpired:
            self._pose_last_sent = current  # Do not replay; the next tick creates a new reference.
        except CommandRejected as exc:
            self._abort_search_pose(str(exc))
        except MotorError as exc:
            self._motor_fault(exc)

    def _advance_search_pose(self, current):
        self._pose_index += 1
        if self._pose_index == len(SEARCH_POSE):
            self.search_pose_status = 'ready'
        else:
            self._pose_started = current
            self._pose_last_sent = float('-inf')
            self._pose_settled_at = None
            self._pose_last_feedback = None
            self._pose_confirmations = 0
        self._publish('rover/estado', 'state', {'state': self.controller.state,
            'reason': 'search_pose_ready' if self.search_pose_status == 'ready' else 'search_pose_positioning'},
            simulated=self.motors is None)
