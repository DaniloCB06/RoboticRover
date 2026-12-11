"""Phase-gated YOLO and AprilTag processing on the station's WHEP stream."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from pathlib import Path
import signal
import threading
import time
import uuid
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener

import paho.mqtt.client as mqtt

from .competition import ARTIFACT_LABELS, ARTIFACTS, Arena, load_competition_env
from .competition_video import NoRedirect
from .protocol import envelope, parse_time
from .station_mission import StationMission
from .station_apriltag import AprilTagDetector
from .station_navigation import StationNavigation

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[3]
MAX_FRAME_AGE = 1.5
MAX_ROVER_AGE = 7.0


class StationVision(StationNavigation, StationMission):
    def __init__(self, camera_url, model_path, confidence, device, *, arena=None, labels=None):
        self.camera_url = camera_url
        self.model_path = model_path
        self.confidence = confidence
        self.device = device
        self.lock = threading.RLock()
        self.enabled = False
        self.mode = None
        self.manual_enabled = False
        self.online = False
        self.source = None
        self.state_timestamp = None
        self.last_rover = 0.0
        self.generation = 0
        self.latest = None
        self.sequence = 0
        self.result = None
        self.model = None
        self.model_error = None
        self.video_error = None
        self.loading = False
        self.apriltag_detector = None
        self.apriltag_loading = False
        self.apriltag_error = None
        self.labels = dict(ARTIFACT_LABELS if labels is None else labels)
        self.search_id = uuid.uuid4().hex
        self.candidate = []
        self.tag_result = None
        self.detection = None
        self.round_id = None
        self.arena = arena
        self.remote = arena.client("vision-live") if arena else None
        self.server_connected = False
        if self.remote is not None:
            self.remote.on_connect = self.on_server_connect
            self.remote.on_disconnect = self.on_server_disconnect
            self.remote.on_message = self.on_server_message
            self.remote.on_publish = self.on_detection_published
        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                client_id="station-live-vision", protocol=mqtt.MQTTv5)
        self.mqtt.on_connect = self.on_connect
        self.mqtt.on_disconnect = self.on_disconnect
        self.mqtt.on_message = self.on_message
        self._init_mission()
        self._init_station_navigation()

    def apriltag_allowed(self):
        return self.mode in {"BUSCA", "APROXIMACAO"} and self.online and time.monotonic() - self.last_rover < MAX_ROVER_AGE

    def apriltag_eligible(self):
        return self.apriltag_allowed()

    def set_apriltag_enabled(self, enabled):
        with self.lock:
            if not enabled:
                raise ValueError("AprilTag é automático em Busca/Aproximação; o botão da dashboard controla somente as caixas")
            if not self.apriltag_allowed():
                raise ValueError("AprilTag funciona somente em Busca/Aproximação com o Rover conectado")
        return self.status()

    def invalidate(self):
        self.generation += 1
        self.result = None
        self.latest = None
        self.candidate = []
        self.tag_result = None
        self._reset_station_navigation()

    def on_server_connect(self, client, userdata, flags, reason, properties):
        with self.lock:
            self.server_connected = not reason.is_failure
            self.server_state_received = False
        if not reason.is_failure:
            client.subscribe("arena/state", qos=1)
        else:
            LOG.warning("Servidor recusou a conexão para detecções: %s", reason)

    def on_server_disconnect(self, client, userdata, flags, reason, properties):
        with self.lock:
            self.server_connected = False

    def log_detection(self, text, level="INFO"):
        LOG.log(getattr(logging, level), text)
        self.mqtt.publish("rover/log", envelope("log", {"level": level, "message": text},
                                              simulated=False, source="station-vision"), qos=1, retain=False)

    def on_connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            for topic in ("rover/status", "rover/estado", "rover/cmd/ack"):
                client.subscribe(topic, qos=1)

    def on_disconnect(self, client, userdata, flags, reason, properties):
        with self.lock:
            if self.manual_phase():
                self.finish_manual()
            self.online = False
            self.mode = None
            self.state_timestamp = None
            self.invalidate()

    def on_message(self, client, userdata, msg):
        try:
            if len(msg.payload) > 4096:
                return
            packet = json.loads(msg.payload)
            expected = {"rover/status": "status", "rover/estado": "state", "rover/cmd/ack": "ack"}.get(msg.topic)
            if (not isinstance(packet, dict) or packet.get("version") != "1.0"
                    or packet.get("type") != expected or not isinstance(packet.get("data"), dict)
                    or not isinstance(packet.get("source"), str)):
                return
            stamp = parse_time(packet.get("timestamp"))
            age = (datetime.now(timezone.utc) - stamp).total_seconds()
            if not -5 <= age <= MAX_ROVER_AGE:
                return
            with self.lock:
                if expected == 'ack':
                    if packet['source'] in {self.source, 'competition-bridge'} and not msg.retain:
                        self.apply_navigation_ack(packet['data'])
                    return
                self.apply_rover_packet(packet, msg.retain)
                if not self.apriltag_allowed():
                    self.tag_result = None
        except (ValueError, TypeError, RecursionError):
            LOG.warning("Envelope de visão inválido ignorado")

    def status(self):
        with self.lock:
            now = time.monotonic()
            eligible = self.eligible()
            frame = self.latest
            video_online = frame is not None and now - frame[1] < MAX_FRAME_AGE
            result = self.result
            if not eligible or not video_online or (result and now - result["received_at"] > MAX_FRAME_AGE):
                result = None
            if not self.online or now - self.last_rover >= MAX_ROVER_AGE:
                reason = "Aguardando conexão com o Rover"
            elif not eligible:
                reason = "Pausada · disponível na fase manual"
            elif self.model_error:
                reason = self.model_error
            elif self.loading:
                reason = "Carregando modelo…"
            elif not video_online:
                reason = "Aguardando vídeo do Rover"
            elif not result:
                reason = "Analisando imagem…"
            else:
                reason = "Detecção ativa · " + str(len(result["boxes"])) + " objeto(s)"
            return {"enabled": self.enabled, "automatic": True, "eligible": eligible,
                    "active": eligible and video_online and self.model is not None and not self.model_error,
                    "mode": self.mode, "source": self.source, "reason": reason, "camera_url": self.camera_url,
                    "video_error": self.video_error, "model_ready": self.model is not None,
                    "competition_enabled": self.remote is not None, "server_connected": self.server_connected,
                    "apriltag": self.apriltag_status(now, video_online),
                    **self.mission_status(),
                    "generation": self.generation,
                    "result": ({key: value for key, value in result.items() if key != "received_at"}
                               | {"age_ms": round((now - result["received_at"]) * 1000)}) if result else None}

    def apriltag_status(self, now, video_online):
        eligible = self.apriltag_eligible()
        result = self.tag_result
        if not eligible or not video_online or (result and now - result["received_at"] > MAX_FRAME_AGE):
            result = None
        if not self.apriltag_allowed():
            reason = "Disponível somente em Busca e Aproximação com o Rover conectado"
        elif self.apriltag_error:
            reason = self.apriltag_error
        elif self.apriltag_loading:
            reason = "Carregando detector AprilTag…"
        elif not video_online:
            reason = "Aguardando vídeo do Rover"
        elif not result:
            reason = "Procurando AprilTags…"
        else:
            reason = str(len(result["boxes"])) + " AprilTag(s)"
            if not self.apriltag_detector.calibrated:
                reason += " · distância estimada, câmera sem calibração salva"
        detector = self.apriltag_detector
        return {"enabled": eligible, "automatic": True, "allowed": self.apriltag_allowed(), "eligible": eligible,
                "active": eligible and video_online and detector is not None and not self.apriltag_error,
                "reason": reason, "family": self.tag_family, "calibrated": bool(detector and detector.calibrated),
                "tag_size_m": detector.tag_size_m if detector else None,
                "result": ({key: value for key, value in result.items() if key != "received_at"}
                           | {"age_ms": round((now - result["received_at"]) * 1000)}) if result else None}

    def detect_apriltags(self, frame, generation):
        with self.lock:
            if not self.apriltag_eligible() or generation != self.generation:
                return None
            detector = self.apriltag_detector
        if detector is None:
            detector = AprilTagDetector(self.tag_family)
        # Check phase immediately before starting native work; never hold the MQTT lock during inference.
        with self.lock:
            if not self.apriltag_eligible() or generation != self.generation:
                return None
            self.apriltag_detector = detector
        return detector.detect(frame)  # A phase change discards this in-flight result in infer_apriltags.

    async def infer_apriltags(self, stopped):
        processed = None
        retry_at = 0.0
        while not stopped.is_set():
            with self.lock:
                frame, generation = self.latest, self.generation
                eligible = self.apriltag_eligible()
                if not eligible:
                    self.tag_result = None
                ready = (eligible and frame and (generation, frame[0]) != processed
                         and time.monotonic() - frame[1] < MAX_FRAME_AGE and time.monotonic() >= retry_at)
                if ready:
                    self.apriltag_loading = self.apriltag_detector is None
            if not ready:
                await asyncio.sleep(.03)
                continue
            processed = (generation, frame[0])
            started = time.monotonic()
            try:
                boxes = await asyncio.to_thread(self.detect_apriltags, frame[2], generation)
                with self.lock:
                    if boxes is not None and self.apriltag_eligible() and generation == self.generation:
                        self.apriltag_error = None
                        self.tag_result = {"frame_id": frame[0], "received_at": frame[1],
                                           "observed_at": (datetime.now(timezone.utc) - timedelta(
                                               seconds=time.monotonic() - frame[1])).isoformat(),
                                           "width": frame[2].width, "height": frame[2].height,
                                           "inference_ms": round((time.monotonic() - started) * 1000), "boxes": boxes}
            except Exception as exc:
                LOG.exception("Detecção AprilTag indisponível")
                with self.lock:
                    if generation == self.generation:
                        self.tag_result = None
                        if isinstance(exc, ImportError):
                            self.apriltag_error = "Instale competition-apriltag na estação"
                        elif isinstance(exc, (OSError, ValueError, KeyError, TypeError)):
                            self.apriltag_error = "Confira tamanho/calibração AprilTag · " + str(exc)[:180]
                        else:
                            self.apriltag_error = "Falha no detector AprilTag · consulte o log de visão"
                retry_at = time.monotonic() + 10
            finally:
                with self.lock:
                    self.apriltag_loading = False
            await asyncio.sleep(.03)

    async def navigate(self, stopped):
        while not stopped.is_set():
            with self.lock:
                self.navigation_step()
            await asyncio.sleep(.04)

    def load_model(self):
        if self.model is None:
            if not self.model_path.is_file():
                raise FileNotFoundError(f"Modelo ausente: {self.model_path.name}")
            from ultralytics import YOLO
            self.model = YOLO(str(self.model_path))

    def predict(self, frame):
        self.load_model()
        prediction = self.model.predict(frame.to_ndarray(format="bgr24"), conf=self.confidence,
                                        device=self.device, verbose=False)[0]
        boxes = []
        for box in prediction.boxes:
            coordinates = [float(value) for value in box.xyxyn[0].tolist()]
            confidence = float(box.conf.item())
            if not all(math.isfinite(value) for value in [*coordinates, confidence]) or not 0 <= confidence <= 1:
                continue
            label = str(prediction.names[int(box.cls.item())])
            boxes.append({"xyxy": [max(0.0, min(1.0, value)) for value in coordinates],
                          "class": label, "artifact": self.labels.get(label), "confidence": confidence})
        return boxes

    async def infer(self, stopped):
        processed = None
        retry_at = 0.0
        while not stopped.is_set():
            self.send_detection()
            with self.lock:
                frame = self.latest
                eligible = self.eligible()
                generation = self.generation
                if not eligible:
                    self.result = None
                    self.candidate = []
                load_model = eligible and self.model is None and time.monotonic() >= retry_at
                ready = (eligible and frame and (generation, frame[0]) != processed
                         and time.monotonic() - frame[1] < MAX_FRAME_AGE
                         and time.monotonic() >= retry_at)
                if load_model:
                    self.loading = True
            if not ready and not load_model:
                await asyncio.sleep(0.03)
                continue
            if not load_model:
                processed = (generation, frame[0])
            started = time.monotonic()
            try:
                if load_model:
                    await asyncio.to_thread(self.load_model)
                    with self.lock:
                        self.model_error = None
                    continue
                boxes = await asyncio.to_thread(self.predict, frame[2])
                with self.lock:
                    self.model_error = None
                    if self.eligible() and generation == self.generation:
                        self.result = {"frame_id": frame[0], "received_at": frame[1],
                                       "width": frame[2].width, "height": frame[2].height,
                                       "inference_ms": round((time.monotonic() - started) * 1000),
                                       "boxes": boxes}
                        self.confirm_detection(boxes, frame[1])
            except Exception as exc:
                LOG.exception("Inferência indisponível")
                with self.lock:
                    self.candidate = []
                    if "numpy is not available" in str(exc).lower():
                        self.model_error = "NumPy incompatível com o PyTorch · reinstale as dependências de visão e reinicie"
                    elif isinstance(exc, ImportError):
                        self.model_error = "Instale competition-vision na estação"
                    elif isinstance(exc, FileNotFoundError):
                        self.model_error = str(exc)
                    else:
                        self.model_error = "Falha no modelo · consulte o log de visão"
                    self.result = None
                retry_at = time.monotonic() + 10
            finally:
                with self.lock:
                    self.loading = False

    def offer(self, sdp):
        http = build_opener(NoRedirect())
        request = Request(self.camera_url, data=sdp.encode(), method="POST",
                          headers={"Content-Type": "application/sdp"})
        with http.open(request, timeout=5) as response:
            resource = urljoin(self.camera_url, response.headers.get("Location", ""))
            if response.status != 201 or not response.headers.get("Location"):
                raise ValueError("WHEP sem sessão válida")
            if urlsplit(resource)[:2] != urlsplit(self.camera_url)[:2]:
                raise ValueError("Sessão WHEP fora da estação")
            answer = response.read(65537)
            if not answer or len(answer) > 65536:
                raise ValueError("SDP WHEP inválido")
            return answer.decode(), resource

    async def receive(self, stopped):
        from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

        while not stopped.is_set():
            peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
            tasks = []
            resource = None
            failed = asyncio.Event()

            async def consume(track):
                try:
                    while not stopped.is_set():
                        frame = await asyncio.wait_for(track.recv(), timeout=5)
                        with self.lock:
                            self.sequence += 1
                            self.latest = (self.sequence, time.monotonic(), frame)
                            self.video_error = None
                finally:
                    failed.set()

            @peer.on("track")
            def on_track(track):
                if track.kind == "video":
                    tasks.append(asyncio.create_task(consume(track)))

            @peer.on("connectionstatechange")
            def on_connection():
                if peer.connectionState in {"failed", "closed", "disconnected"}:
                    failed.set()

            try:
                peer.addTransceiver("video", direction="recvonly")
                await peer.setLocalDescription(await peer.createOffer())
                answer, resource = await asyncio.to_thread(self.offer, peer.localDescription.sdp)
                await peer.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
                deadline = time.monotonic() + 10
                initial_sequence = self.sequence
                while not stopped.is_set() and not failed.is_set():
                    if self.sequence == initial_sequence and time.monotonic() > deadline:
                        raise TimeoutError("WHEP sem quadros novos")
                    await asyncio.sleep(0.1)
            except Exception as exc:
                LOG.warning("Vídeo para inferência indisponível: %s", exc)
                with self.lock:
                    self.video_error = "Vídeo indisponível; reconectando"
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await peer.close()
                if resource:
                    def close_session():
                        with build_opener(NoRedirect()).open(Request(resource, method="DELETE"), timeout=2):
                            pass
                    try:
                        await asyncio.to_thread(close_session)
                    except OSError:
                        pass
                with self.lock:
                    self.invalidate()
            try:
                await asyncio.wait_for(stopped.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass


def handler_for(vision):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(2)

        def respond(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if self.path != "/vision":
                self.respond(404, {"error": "NOT_FOUND"})
                return
            self.respond(200, vision.status())

        def do_POST(self):
            if self.path != "/vision":
                self.respond(404, {"error": "NOT_FOUND"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 256:
                    raise ValueError("invalid length")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("invalid body")
            except (ValueError, TypeError, RecursionError):
                self.respond(400, {"error": "INVALID_VISION_REQUEST"})
                return
            try:
                action = body.get("action", "inference")
                if action == "publish":
                    result = vision.request_publication()
                elif action == "select":
                    result = vision.configure_desired(body.get("artifact"))
                elif action == "clear_visits":
                    result = vision.clear_visits()
                elif action == "apriltag" and type(body.get("enabled")) is bool:
                    result = vision.set_apriltag_enabled(body["enabled"])
                elif action == 'navigation':
                    result = vision.configure_navigation(body.get('linear_pwm'), body.get('angular_pwm'))
                elif action == "inference" and type(body.get("enabled")) is bool:
                    result = vision.set_enabled(body["enabled"])
                else:
                    raise ValueError("Operação de visão inválida")
            except (ValueError, OSError) as exc:
                self.respond(409, {"error": str(exc)})
                return
            self.respond(200, result)

        def log_message(self, *_):
            pass
    return Handler


async def run(vision, port):
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stopped.set)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_for(vision))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    vision.mqtt.connect_async(os.getenv("MQTT_HOST", "127.0.0.1"),
                              int(os.getenv("MQTT_PORT", "1883")), keepalive=5)
    vision.mqtt.loop_start()
    if vision.remote is not None:
        vision.remote.connect_async(vision.arena.host, vision.arena.port, keepalive=5)
        vision.remote.loop_start()
    tasks = [asyncio.create_task(vision.receive(stopped)), asyncio.create_task(vision.infer(stopped)),
             asyncio.create_task(vision.infer_apriltags(stopped)), asyncio.create_task(vision.navigate(stopped))]
    stop_task = asyncio.create_task(stopped.wait())
    try:
        done, _ = await asyncio.wait([stop_task, *tasks], return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task is not stop_task:
                await task
    finally:
        stopped.set()
        if vision.manual_phase():
            vision.finish_manual()
        await asyncio.gather(stop_task, *tasks, return_exceptions=True)
        if vision.remote is not None:
            vision.remote.disconnect()
            vision.remote.loop_stop()
        vision.mqtt.disconnect()
        vision.mqtt.loop_stop()
        await asyncio.to_thread(server.shutdown)
        server.server_close()


def main():
    load_competition_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whep", default=os.getenv("ROVER_CAMERA_URL"))
    parser.add_argument("--port", type=int, default=8891)
    parser.add_argument("--model", type=Path, default=Path(os.getenv("STATION_VISION_MODEL") or ROOT / "vision/weights_model.pt"))
    parser.add_argument("--confidence", type=float, default=float(os.getenv("STATION_VISION_CONFIDENCE", "0.6")))
    parser.add_argument("--device", default=os.getenv("STATION_VISION_DEVICE", "cpu"))
    parser.add_argument("--competition-detections", action="store_true", help="Enviar identificações confirmadas ao professor")
    parser.add_argument("--labels", type=Path, default=os.getenv("STATION_VISION_LABELS") or None,
                        help="JSON de associações entre classes do modelo e classes do contrato")
    args = parser.parse_args()
    if not args.whep or urlsplit(args.whep).scheme not in {"http", "https"}:
        parser.error("Informe --whep com a URL do vídeo local da estação")
    if not 1 <= args.port <= 65535 or not math.isfinite(args.confidence) or not 0 < args.confidence <= 1:
        parser.error("Porta ou confiança inválida")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aioice").setLevel(logging.WARNING)
    try:
        overrides = json.loads(args.labels.read_text(encoding="utf-8")) if args.labels else {}
        if (not isinstance(overrides, dict) or any(not isinstance(key, str) or not isinstance(value, str)
                or value not in ARTIFACTS for key, value in overrides.items())):
            raise ValueError("O arquivo de classes deve mapear apenas para nomes do contrato")
        arena = Arena.from_env() if args.competition_detections else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    vision = StationVision(args.whep, args.model, args.confidence, args.device,
                           arena=arena, labels=ARTIFACT_LABELS | overrides)
    asyncio.run(run(vision, args.port))


if __name__ == "__main__":
    main()
