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
