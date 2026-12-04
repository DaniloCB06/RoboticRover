"""Mission events for the future navigator; no autonomous driving is implemented here."""
import json
import os
from pathlib import Path
import uuid

from .motors import MotorError


class RoverNavigation:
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
        # Seguidor de AprilTag automático: só liga com ROVER_APRILTAG_APPROACH=1.
        self._apriltag_enabled = os.getenv("ROVER_APRILTAG_APPROACH", "0") == "1"
        self._apriltag_url = os.getenv("ROVER_CAMERA_SNAPSHOT_URL", "http://127.0.0.1:8080/snapshot.jpg")
        self._apriltag_family = os.getenv("STATION_TAG_FAMILY", "tag25h9")
        self._apriltag_last_run = 0.0
        self._apriltag_detector = None
        self._apriltag_seguidor = None

    def _ler_tags_da_camera(self):
        """Pega uma foto do camera.py (sem abrir a webcam de novo) e devolve as tags.

        Retorna um dicionário {tag_id: (x, z)}.
        """
        import urllib.request
        import cv2
        import numpy
        from pupil_apriltags import Detector
        from vision.seguidor_apriltag_pi3 import CAMERA_PARAMS, TAMANHO_TAG_M

        if self._apriltag_detector is None:
            self._apriltag_detector = Detector(families=self._apriltag_family, nthreads=2)
        with urllib.request.urlopen(self._apriltag_url, timeout=0.3) as resposta:
            jpeg = resposta.read()
        imagem = cv2.imdecode(numpy.frombuffer(jpeg, dtype=numpy.uint8), cv2.IMREAD_GRAYSCALE)
        if imagem is None:
            return {}
        tags = self._apriltag_detector.detect(imagem, estimate_tag_pose=True,
                                              camera_params=CAMERA_PARAMS, tag_size=TAMANHO_TAG_M)
        poses = {}
        for tag in tags:
            t = tag.pose_t.flatten()
            poses[int(tag.tag_id)] = (float(t[0]), float(t[2]))
        return poses

    def _run_apriltag_step(self, current):
        """Um passo do seguidor: BUSCA acha a tag, APROXIMACAO anda até 15 cm."""
        if not self._apriltag_enabled:
            return
        if current - self._apriltag_last_run < 0.10:
            return
        self._apriltag_last_run = current
        if self.controller.state not in ("BUSCA", "APROXIMACAO"):
            return
        if not self.controller.station_ok(at=current):
            return

        from vision.seguidor_apriltag_pi3 import SeguidorAprilTag, calcular_pwm

        try:
            poses = self._ler_tags_da_camera()
        except Exception:
            poses = {}  # sem foto: conta como "não viu a tag"

        if self.controller.state == "BUSCA":
            for tag_id in poses:
                if tag_id not in self.visited_tags:
                    self.target_tag = tag_id
                    self.controller.state = "APROXIMACAO"
                    self._apriltag_seguidor = SeguidorAprilTag(controller=None)
                    self._publish("rover/estado", "state", {"state": "APROXIMACAO",
                                  "reason": "apriltag_target_found"}, simulated=self.motors is None)
                    break
            return

        # Estado APROXIMACAO
        if self._apriltag_seguidor is None:
            self._apriltag_seguidor = SeguidorAprilTag(controller=None)
        pose = poses.get(self.target_tag)
        try:
            if pose is not None and calcular_pwm(pose[0], pose[1])[2]:
                self.complete_approach(self.target_tag, self.navigation_session)
                return
            pwm_esq, pwm_dir = self._apriltag_seguidor.atualizar(pose, agora=current)
            if self.motors is None:
                return
            if (pwm_esq, pwm_dir) == (0, 0):
                self._stop_motors()
            else:
                self.motors.set_wheels(pwm_esq, pwm_dir, 250)
        except MotorError as exc:
            self._motor_fault(exc)
        except ValueError:
            self._stop_motors()

    def _save_visits(self, values):
        self.visits_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.visits_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(sorted(values)) + "\n")
        temporary.replace(self.visits_path)
        self.visited_tags = set(values)

    def _navigation_fields(self):
        return {"visited_tags": sorted(self.visited_tags), "target_tag": self.target_tag,
                "navigation_session": self.navigation_session}

    def _navigation_stop(self):
        self._stop_motors()
        if self.motors is not None and self.motors.fault:
            raise MotorError(self.motors.fault)

    def _prepare_navigation(self, packet):
        if packet.event_type == "mode_command" and packet.data["mode"] == "BUSCA":
            self.navigation_session = uuid.uuid4().hex
            self.target_tag = None

    def complete_approach(self, tag, search_id):
        """Future navigator calls this only after confirming arrival and motor stop."""
        with self._lock:
            if (search_id != self.navigation_session or tag != self.target_tag
                    or type(tag) is not int or not 0 <= tag <= 65535
                    or self.controller.state != "APROXIMACAO" or not self.controller.station_ok()
                    or tag in self.visited_tags):
                raise ValueError("arrival_target_or_state_mismatch")
            self._navigation_stop()
            self._save_visits(self.visited_tags | {tag})
            if not self.controller.approach_completed(enter_manual=True):
                raise ValueError("arrival_not_authorized")
            self._publish("rover/estado", "state", {"state": self.controller.state,
                          "reason": "approach_completed"}, simulated=self.motors is None)

    def _handle_navigation(self, packet):
        data, accepted, reason = packet.data, False, "mission_event_rejected"
        action, tag = data["action"], data.get("tag")
        previous = self.controller.state
        try:
            if packet.source != os.getenv("NAVIGATION_SOURCE", "station-navigation"):
                raise ValueError("navigation_source_rejected")
            if not self.controller.station_ok():
                raise ValueError("station_heartbeat_missing")
            if action == "reset_visits":
                if self.controller.state != "SEGURO_ESPERA":
                    raise ValueError("reset_visits_requires_wait")
                self._navigation_stop()
                self._save_visits(set())
            else:
                if data["search_id"] != self.navigation_session:
                    raise ValueError("navigation_session_mismatch")
                if action == "target":
                    duplicate = self.controller.state == "APROXIMACAO" and tag == self.target_tag
                    if not duplicate and (self.controller.state != "BUSCA" or tag in self.visited_tags):
                        raise ValueError("tag_already_visited_or_target_locked")
                    if not duplicate:
                        self._navigation_stop()
                        self.target_tag = tag
                        self.controller.state = "APROXIMACAO"
                elif (self.controller.state == "CAPTURA_MANUAL" and tag == self.target_tag
                      and tag in self.visited_tags):
                    pass  # QoS 1 duplicate: acknowledge without another visit or manual session.
                else:
                    self.complete_approach(tag, data["search_id"])
            accepted, reason = True, "mission_" + action
        except MotorError as exc:
            self._motor_fault(exc)
            reason = "motor_serial_fault"
        except (OSError, ValueError) as exc:
            reason = str(exc)
            if isinstance(exc, OSError):
                self._stop_motors()
                self.controller.state = "SEGURO_ESPERA"
                self.controller.manual_authorized = False
        self._publish("rover/cmd/ack", "ack", {"command_id": data["command_id"], "accepted": accepted,
            "reason": reason, "state": self.controller.state,
            "execution": "mega_accepted" if accepted and self.motors else "simulated_only",
            "navigation": True}, simulated=self.motors is None)
        if accepted or previous != self.controller.state:
            self._publish("rover/estado", "state", {"state": self.controller.state, "reason": reason},
                          simulated=self.motors is None)
