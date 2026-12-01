"""Live YOLO inference on the base station's WHEP stream; never controls motors."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from pathlib import Path
import signal
import threading
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener

import paho.mqtt.client as mqtt

from .competition import load_competition_env
from .competition_video import NoRedirect
from .protocol import MODES, parse_time

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[3]
ACTIVE_MODES = {"BUSCA", "APROXIMACAO"}
MAX_FRAME_AGE = 1.5
MAX_ROVER_AGE = 7.0


class StationVision:
    def __init__(self, camera_url, model_path, confidence, device):
        self.camera_url = camera_url
        self.model_path = model_path
        self.confidence = confidence
        self.device = device
        self.lock = threading.RLock()
        self.enabled = True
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
        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                client_id="station-live-vision", protocol=mqtt.MQTTv5)
        self.mqtt.on_connect = self.on_connect
        self.mqtt.on_disconnect = self.on_disconnect
        self.mqtt.on_message = self.on_message

    def invalidate(self):
        self.generation += 1
        self.result = None
        self.latest = None

    def eligible(self):
        return (self.enabled and self.online and self.mode in ACTIVE_MODES
                and not self.manual_enabled and time.monotonic() - self.last_rover < MAX_ROVER_AGE)

    def on_connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            for topic in ("rover/status", "rover/estado"):
                client.subscribe(topic, qos=1)

    def on_disconnect(self, client, userdata, flags, reason, properties):
        with self.lock:
            self.online = False
            self.mode = None
            self.state_timestamp = None
            self.invalidate()

    def on_message(self, client, userdata, msg):
        try:
            if len(msg.payload) > 4096:
                return
            packet = json.loads(msg.payload)
            expected = {"rover/status": "status", "rover/estado": "state"}.get(msg.topic)
            if (not isinstance(packet, dict) or packet.get("version") != "1.0"
                    or packet.get("type") != expected or not isinstance(packet.get("data"), dict)
                    or not isinstance(packet.get("source"), str)):
                return
            stamp = parse_time(packet.get("timestamp"))
            age = (datetime.now(timezone.utc) - stamp).total_seconds()
            if not -5 <= age <= MAX_ROVER_AGE:
                return
            data = packet["data"]
            with self.lock:
                if expected == "status":
                    if self.source != packet["source"]:
                        self.source = packet["source"]
                        self.mode = None
                        self.state_timestamp = None
                        self.invalidate()
                    self.online = data.get("online") is True
                    self.last_rover = time.monotonic() if self.online and not msg.retain else 0.0
                    if not self.online:
                        self.mode = None
                        self.state_timestamp = None
                        self.invalidate()
                elif (not msg.retain and packet["source"] == self.source
                      and data.get("state") in MODES
                      and (self.state_timestamp is None or stamp >= self.state_timestamp)):
                    mode, manual = data["state"], data.get("manual_enabled") is True
                    if (mode, manual) != (self.mode, self.manual_enabled):
                        self.invalidate()
                    self.mode, self.manual_enabled = mode, manual
                    self.state_timestamp = stamp
                    self.last_rover = time.monotonic()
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
            if not self.enabled:
                reason = "Detecção desligada"
            elif not self.online or now - self.last_rover >= MAX_ROVER_AGE:
                reason = "Aguardando conexão com o Rover"
            elif not eligible:
                reason = "Pausada · disponível em busca e aproximação"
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
            return {"enabled": self.enabled, "eligible": eligible,
                    "active": eligible and video_online and self.model is not None and not self.model_error,
                    "mode": self.mode, "source": self.source, "reason": reason, "camera_url": self.camera_url,
                    "video_error": self.video_error, "model_ready": self.model is not None,
                    "generation": self.generation,
                    "result": ({key: value for key, value in result.items() if key != "received_at"}
                               | {"age_ms": round((now - result["received_at"]) * 1000)}) if result else None}

    def set_enabled(self, enabled):
        with self.lock:
            if enabled != self.enabled:
                self.enabled = enabled
                self.invalidate()
        return self.status()

    def predict(self, frame):
        if self.model is None:
            if not self.model_path.is_file():
                raise FileNotFoundError(f"Modelo ausente: {self.model_path.name}")
            from ultralytics import YOLO
            self.model = YOLO(str(self.model_path))
        prediction = self.model.predict(frame.to_ndarray(format="bgr24"), conf=self.confidence,
                                        device=self.device, verbose=False)[0]
        boxes = []
        for box in prediction.boxes:
            boxes.append({"xyxy": [max(0.0, min(1.0, float(value))) for value in box.xyxyn[0].tolist()],
                          "class": str(prediction.names[int(box.cls.item())]),
                          "confidence": float(box.conf.item())})
        return boxes

    async def infer(self, stopped):
        processed = None
        retry_at = 0.0
        while not stopped.is_set():
            with self.lock:
                frame = self.latest
                eligible = self.eligible()
                generation = self.generation
                if not eligible:
                    self.result = None
                ready = (eligible and frame and (generation, frame[0]) != processed
                         and time.monotonic() - frame[1] < MAX_FRAME_AGE
                         and time.monotonic() >= retry_at)
                if ready:
                    self.loading = self.model is None
            if not ready:
                await asyncio.sleep(0.03)
                continue
            processed = (generation, frame[0])
            started = time.monotonic()
            try:
                boxes = await asyncio.to_thread(self.predict, frame[2])
                with self.lock:
                    self.model_error = None
                    if self.eligible() and generation == self.generation:
                        self.result = {"frame_id": frame[0], "received_at": frame[1],
                                       "width": frame[2].width, "height": frame[2].height,
                                       "inference_ms": round((time.monotonic() - started) * 1000),
                                       "boxes": boxes}
            except Exception as exc:
                LOG.exception("Inferência indisponível")
                with self.lock:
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
                if not isinstance(body, dict) or type(body.get("enabled")) is not bool:
                    raise ValueError("enabled must be boolean")
            except (ValueError, TypeError, RecursionError):
                self.respond(400, {"error": "INVALID_VISION_REQUEST"})
                return
            self.respond(200, vision.set_enabled(body["enabled"]))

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
    tasks = [asyncio.create_task(vision.receive(stopped)), asyncio.create_task(vision.infer(stopped))]
    stop_task = asyncio.create_task(stopped.wait())
    try:
        done, _ = await asyncio.wait([stop_task, *tasks], return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task is not stop_task:
                await task
    finally:
        stopped.set()
        await asyncio.gather(stop_task, *tasks, return_exceptions=True)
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
    args = parser.parse_args()
    if not args.whep or urlsplit(args.whep).scheme not in {"http", "https"}:
        parser.error("Informe --whep com a URL do vídeo local da estação")
    if not 1 <= args.port <= 65535 or not math.isfinite(args.confidence) or not 0 < args.confidence <= 1:
        parser.error("Porta ou confiança inválida")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aioice").setLevel(logging.WARNING)
    vision = StationVision(args.whep, args.model, args.confidence, args.device)
    asyncio.run(run(vision, args.port))


if __name__ == "__main__":
    main()
