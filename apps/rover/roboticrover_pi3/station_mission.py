"""Station mission lifecycle: tags, manual identification and explicit/fallback publication."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time
import uuid

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

from .competition import ARTIFACTS, epoch_ms, message
from .protocol import MODES, envelope, parse_time

MANUAL_MODES = {"CAPTURA_MANUAL", "AGUARDANDO_PEGA"}
AUTO_MODES = {"BUSCA", "APROXIMACAO"}


class StationMission:
    def _init_mission(self):
        self.enabled = False
        self.desired_artifact = None
        self.search_desired = None
        self.target_tag = None
        self.visited_tags = set()
        self.navigation_session = None
        self.search_pose_status = 'idle'
        self.search_pose_joint = None
        self.search_pose_error = None
        self.motor_backend = "simulation"
        self.tag_family = os.getenv("STATION_TAG_FAMILY", "tag25h9")
        self.tag_result = None
        self.navigation_error = None
        self.server_state_received = False
        self.outbox_path = Path(os.getenv("STATION_PUBLICATIONS_FILE", ".runtime/vision-publications.json"))
        self.outbox = {}
        if self.outbox_path.exists():
            stored = json.loads(self.outbox_path.read_text())
            if not isinstance(stored, dict) or not isinstance(stored.get("publications", []), list):
                raise ValueError("Arquivo de publicações inválido")
            desired = stored.get("desired_artifact")
            self.desired_artifact = desired if isinstance(desired, str) and desired in ARTIFACTS else None
            for record in stored.get("publications", []):
                if (not isinstance(record, dict) or record.get("artifact") not in ARTIFACTS
                        or not isinstance(record.get("identification"), str)
                        or type(record.get("conf")) not in (int, float) or not 0 <= record["conf"] <= 1):
                    raise ValueError("Identificação persistida inválida")
                record.pop("mid", None)
                if record.get("delivery") == "pending":
                    record["delivery"] = "unconfirmed"
                self.outbox[record["identification"]] = record
            latest = stored.get("last_detection")
            if "last_detection" not in stored and self.outbox:
                latest = dict(next(reversed(self.outbox.values())))
            if latest is not None:
                if (not isinstance(latest, dict) or not isinstance(latest.get("identification"), str)
                        or not isinstance(latest.get("label"), str)
                        or latest.get("artifact") is not None and (not isinstance(latest["artifact"], str)
                                                                  or latest["artifact"] not in ARTIFACTS)
                        or type(latest.get("conf")) not in (int, float) or not 0 <= latest["conf"] <= 1):
                    raise ValueError("Última identificação persistida inválida")
                latest.pop("mid", None)
                self.detection = latest
                publication = self.outbox.get(latest["identification"])
                if publication:
                    self._update_current_publication(publication)
        self.last_detection_saved_at = time.monotonic()
        self.last_detection_saved_conf = self.detection.get("conf") if self.detection else None

    def _update_current_publication(self, record):
        if self.detection and self.detection["identification"] == record["identification"]:
            for key in ("delivery", "requested", "automatic", "ts", "round_id"):
                if key in record:
                    self.detection[key] = record[key]

    def _save_outbox(self):
        self.outbox_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.outbox_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"desired_artifact": self.desired_artifact,
            "last_detection": self.detection,
            "publications": [{key: value for key, value in record.items() if key != "mid"}
                             for record in self.outbox.values()]}, ensure_ascii=False, allow_nan=False) + "\n")
        temporary.replace(self.outbox_path)
        self.last_detection_saved_at = time.monotonic()
        self.last_detection_saved_conf = self.detection.get("conf") if self.detection else None

    def manual_phase(self):
        return self.manual_enabled and self.mode in MANUAL_MODES

    def eligible(self):
        return (self.enabled and self.manual_phase() and self.online
                and time.monotonic() - self.last_rover < 7)

    def begin_search(self):
        self.search_id = uuid.uuid4().hex
        self.search_desired = self.desired_artifact
        self.enabled = False
        self.navigation_error = None
        self.tag_result = None
        self.invalidate()

    def finish_manual(self):
        if self.detection and not self.detection.get("requested"):
            self.request_publication(automatic=True)
        elif not self.detection:
            self.log_detection("Fase manual finalizada sem artefato identificado; nenhuma classe foi inventada", "WARNING")
        self.enabled = False

    def apply_rover_packet(self, packet, retained):
        data, kind = packet["data"], packet["type"]
        if kind == "status" and self.source != packet["source"]:
            if self.manual_phase():
                self.finish_manual()
            self.source = packet["source"]
            self.mode, self.manual_enabled = None, False
            self.state_timestamp = None
            self.enabled = False
            self.invalidate()
        if packet["source"] != self.source:
            return
        if kind == "state":
            stamp = parse_time(packet["timestamp"])
            if (retained or data.get("state") not in MODES
                    or self.state_timestamp is not None and stamp < self.state_timestamp):
                return
        visits = data.get("visited_tags")
        if isinstance(visits, list) and all(type(tag) is int and 0 <= tag <= 65535 for tag in visits):
            self.visited_tags = set(visits)
        if "target_tag" in data:
            tag = data["target_tag"]
            self.target_tag = tag if type(tag) is int and 0 <= tag <= 65535 else None
        if "navigation_session" in data:
            self.navigation_session = data["navigation_session"]
        if 'navigation_error' in data:
            self.navigation_error = data['navigation_error']
        if data.get('search_pose_status') in {'idle', 'positioning', 'ready', 'failed', 'cancelled'}:
            self.search_pose_status = data['search_pose_status']
            self.search_pose_joint = data.get('search_pose_joint') if type(data.get('search_pose_joint')) is int and data['search_pose_joint'] in (1, 3, 4) else None
            self.search_pose_error = data.get('search_pose_error')
        if "motor_backend" in data:
            self.motor_backend = data["motor_backend"]
        if kind == "status":
            online = data.get("online") is True
            if not online and self.manual_phase():
                self.finish_manual()
            self.online = online
            self.last_rover = time.monotonic() if online and not retained else 0
            if not online:
                self.mode, self.manual_enabled = None, False
                self.state_timestamp = None
                self.enabled = False
                self.invalidate()
            return
        mode, manual = data["state"], data.get("manual_enabled") is True
        was_manual = self.manual_phase()
        next_manual = manual and mode in MANUAL_MODES
        if was_manual and not next_manual:
            self.finish_manual()
        if mode == "BUSCA" and self.mode != "BUSCA":
            self.begin_search()
        if (mode, manual) != (self.mode, self.manual_enabled):
            self.invalidate()
        if next_manual and not was_manual:
            if self.mode not in AUTO_MODES:
                self.search_desired = self.desired_artifact
            self.search_id = (f"{self.navigation_session}:tag:{self.target_tag}" if self.navigation_session
                              and self.target_tag is not None else uuid.uuid4().hex)
        self.mode, self.manual_enabled = mode, manual
        self.enabled = bool(next_manual)
        self.state_timestamp = stamp
        self.last_rover = time.monotonic()

    def set_enabled(self, enabled):
        with self.lock:
            if not enabled:
                raise ValueError("A identificação é automática no manual; o botão da dashboard controla somente as caixas")
            if not self.manual_phase():
                raise ValueError("A identificação de peças funciona somente na fase manual")
        return self.status()

    def configure_desired(self, artifact):
        with self.lock:
            if artifact is not None and (not isinstance(artifact, str) or artifact not in ARTIFACTS):
                raise ValueError("Peça desejada inválida")
            if self.mode in AUTO_MODES:
                raise ValueError("Escolha a peça antes de iniciar uma nova busca")
            self.desired_artifact = artifact
            self._save_outbox()
        return self.status()

    def confirm_detection(self, boxes, received_at):
        options = [box for box in boxes if box["confidence"] >= self.confidence]
        if len({box["class"] for box in options}) != 1 or time.monotonic() - received_at >= 1.5:
            self.candidate = []
            return
        best = max(options, key=lambda box: box["confidence"])
        label = best["class"]
        if self.candidate and self.candidate[-1][0] != label:
            self.candidate = []
        self.candidate.append((label, best["confidence"]))
        self.candidate = self.candidate[-3:]
        if len(self.candidate) < 3:
            return
        artifact = self.labels.get(label)
        previous = self.detection
        same_object = (previous and previous["label"] == label
                       and previous.get("context_id", previous["identification"]) == self.search_id)
        self.detection = {"identification": previous["identification"] if same_object else uuid.uuid4().hex,
            "context_id": self.search_id, "label": label, "artifact": artifact,
            "conf": min(conf for _, conf in self.candidate), "ts": epoch_ms(), "identified_at": epoch_ms(),
            "tag": self.target_tag,
            "round_id": self.round_id, "desired_artifact": self.search_desired,
            "desired": self.search_desired is None or artifact == self.search_desired,
            "requested": False, "delivery": "draft" if artifact else "unmapped"}
        if same_object and previous.get("requested"):
            self._update_current_publication(previous)
        if (not same_object or self.last_detection_saved_conf is None
                or abs(self.detection["conf"] - self.last_detection_saved_conf) >= .01
                or time.monotonic() - self.last_detection_saved_at >= 1):
            self._save_outbox()
        if not same_object:
            self.log_detection(f"Identificação disponível para publicação: {label} ({self.detection['conf']:.0%})")

    def request_publication(self, automatic=False):
        with self.lock:
            if not automatic and not self.manual_phase():
                raise ValueError("Publique a identificação durante a fase manual")
            detection = self.detection
            if not detection or detection.get("artifact") not in ARTIFACTS:
                if automatic:
                    self.log_detection("Sem identificação compatível para publicação automática", "WARNING")
                    return self.status()
                raise ValueError("Ligue a identificação e aguarde uma peça confirmada")
            if detection.get("requested"):
                return self.status()
            while len(self.outbox) >= 256:
                completed = next((key for key, record in self.outbox.items()
                                  if record["delivery"] not in {"waiting_server", "pending"}), None)
                if completed is None:
                    raise ValueError("Há muitas publicações pendentes")
                del self.outbox[completed]
            detection["requested"] = True
            detection["automatic"] = automatic
            stale_round = (detection.get("round_id") is not None and self.round_id is not None
                           and detection["round_id"] != self.round_id)
            detection["delivery"] = "cancelled_round" if stale_round else "waiting_server" if self.remote else "local_only"
            self.outbox[detection["identification"]] = dict(detection)
            self._save_outbox()
            self.log_detection(("Publicação automática" if automatic else "Publicação solicitada") +
                               f": {detection['artifact']} ({detection['conf']:.0%})")
        self.send_detection()
        return self.status()

    def on_server_message(self, client, userdata, msg):
        if msg.topic != "arena/state":
            return
        try:
            data = message(msg.payload, 32768)
            round_id = data.get("round_id")
            if type(round_id) is not int or round_id < 0:
                return
            with self.lock:
                self.round_id = round_id
                self.server_state_received = True
                changed = False
                for record in self.outbox.values():
                    if record.get("round_id") is not None and record["round_id"] != round_id and record["delivery"] == "waiting_server":
                        record["delivery"] = "cancelled_round"
                        self._update_current_publication(record)
                        changed = True
                        self.log_detection("Publicação pendente cancelada: a rodada mudou", "WARNING")
                if changed:
                    self._save_outbox()
        except (ValueError, TypeError):
            self.log_detection("Estado da arena inválido para publicação", "WARNING")

    def send_detection(self):
        with self.lock:
            if not self.remote or not self.server_connected or not self.server_state_received or not self.remote.is_connected():
                return
            for record in self.outbox.values():
                if record["delivery"] != "waiting_server":
                    continue
                if record.get("round_id") is not None and record["round_id"] != self.round_id:
                    continue
                record["round_id"] = self.round_id
                record["ts"] = epoch_ms()
                payload = {"ts": record["ts"], "artifact": record["artifact"], "conf": record["conf"]}
                if record.get("tag") is not None:
                    payload["tag"] = record["tag"]
                properties = Properties(PacketTypes.PUBLISH)
                properties.MessageExpiryInterval = 8
                record["delivery"] = "pending"
                self._update_current_publication(record)
                self._save_outbox()
                info = self.remote.publish(self.arena.topic("detection"), json.dumps(payload, allow_nan=False),
                                           qos=1, retain=False, properties=properties)
                if info.rc == mqtt.MQTT_ERR_SUCCESS:
                    record["mid"] = info.mid
                else:
                    record["delivery"] = "failed"
                self._update_current_publication(record)
                self._save_outbox()

    def on_detection_published(self, client, userdata, mid, reason, properties):
        with self.lock:
            record = next((record for record in self.outbox.values() if record.get("mid") == mid), None)
            if record is None:
                return
            record["delivery"] = "failed" if reason.is_failure else "sent"
            record.pop("mid", None)
            self._update_current_publication(record)
            self._save_outbox()
            self.log_detection(f"Detecção {record['artifact']} · tag {record.get('tag')} · " +
                ("recusada pelo broker" if reason.is_failure else "confirmada pelo broker do professor"),
                "WARNING" if reason.is_failure else "INFO")

    def navigation_command(self, reference):
        if not self.mqtt.is_connected():
            return False
        now = datetime.now(timezone.utc)
        short = reference['action'] in {'drive', 'arrived'}
        data = {"command_id": str(uuid.uuid4()), "search_id": self.navigation_session or "reset",
                "duration_ms": self.navigation_config.lease_ms,
                "expires_at": (now + timedelta(seconds=.50 if short else 2)).isoformat(), **reference}
        properties = Properties(PacketTypes.PUBLISH)
        properties.MessageExpiryInterval = 1 if short else 2
        info = self.mqtt.publish("rover/cmd/navigation", envelope("navigation_command", data, False,
            source=os.getenv("NAVIGATION_SOURCE", "station-navigation")),
            qos=0 if reference["action"] == "drive" else 1, retain=False, properties=properties)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def clear_visits(self):
        with self.lock:
            if self.mode != "SEGURO_ESPERA" or not self.online:
                raise ValueError("Coloque o Rover em espera antes de limpar as tags visitadas")
            self.navigation_command({"action": "reset_visits"})
        return self.status()

    def mission_status(self):
        detection = dict(self.detection) if self.detection else None
        if detection:
            detection.pop("mid", None)
            publication = self.outbox.get(detection["identification"])
            if publication:
                detection["published_conf"] = publication["conf"]
        return {"detection": detection, "desired_artifact": self.desired_artifact,
                "search_desired": self.search_desired, "target_tag": self.target_tag,
                "visited_tags": sorted(self.visited_tags), "navigation_error": self.navigation_error or self._nav_ack_error,
                "navigation_implemented": True, "tag_family": self.tag_family,
                "navigation_status": self.navigation_status,
                "search_pose_status": self.search_pose_status, "search_pose_joint": self.search_pose_joint,
                "search_pose_error": self.search_pose_error,
                "navigation_stop_distance_m": self.navigation_config.stop_distance_m,
                "navigation_max_pwm": self.navigation_config.max_pwm,
                "navigation_controls": {'linear_pwm': self.navigation_linear_pwm, 'angular_pwm': self.navigation_angular_pwm},
                "navigation_last_ack": self.navigation_last_ack,
                "publications": [{key: value for key, value in record.items() if key != "mid"}
                                 for record in list(self.outbox.values())[-16:]],
                "tags": None}
