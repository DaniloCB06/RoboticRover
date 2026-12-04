"""Testes do seguidor de AprilTag ligado ao cliente da Pi 3 (sem câmera nem Mega reais)."""
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from roboticrover_pi3.config import Config
from roboticrover_pi3.main import RoverMqtt
from roboticrover_pi3.motors import MotorConfig, SerialMotors
from vision import DIST_ALVO


# ---------------- SerialMotors.set_wheels ----------------

def motores_falsos(**config):
    """SerialMotors que só anota os pedidos RR1 em vez de usar a USB."""
    motores = SerialMotors(MotorConfig(**config), sleep=lambda s: None)
    motores.serial = object()
    motores.pedidos = []

    def request(op, a=0, b=0, ttl=0):
        motores.pedidos.append((op, a, b))
        motores.armed = op in ("ARM", "WHEELS")

    motores._request = request
    return motores


def test_set_wheels_satura_e_arma():
    m = motores_falsos(pwm=80)
    m.set_wheels(200, -10, 250)
    assert m.pedidos == [("ARM", 0, 0), ("WHEELS", 80, -10)]


def test_set_wheels_zero_desarma_e_inverte_roda():
    m = motores_falsos(pwm=80, invert_left=True)
    m.set_wheels(50, 50, 250)
    assert m.pedidos[-1] == ("WHEELS", -50, 50)
    m.set_wheels(0, 0, 250)
    assert m.pedidos[-1] == ("DISARM", 0, 0)


def test_set_wheels_troca_de_sentido_para_antes():
    m = motores_falsos(pwm=80)
    m.set_wheels(50, 50, 250)
    m.set_wheels(-50, 50, 250)
    assert [p[0] for p in m.pedidos] == ["ARM", "WHEELS", "DISARM", "ARM", "WHEELS"]


def test_set_wheels_com_falha_nao_envia():
    m = motores_falsos()
    m.fault = "USB caiu"
    with pytest.raises(Exception):
        m.set_wheels(50, 50, 250)
    assert m.pedidos == []


# ---------------- Fluxo BUSCA -> APROXIMACAO -> chegada ----------------

@pytest.fixture
def rover(monkeypatch, tmp_path):
    monkeypatch.setenv("ROVER_APRILTAG_APPROACH", "1")
    monkeypatch.setenv("ROVER_VISITED_TAGS_FILE", str(tmp_path / "visitas.json"))
    with patch("roboticrover_pi3.main.mqtt.Client"):
        r = RoverMqtt(Config("127.0.0.1", 1883, "teste", None, None, 5.0, False), motors=MagicMock())
    r.motors.fault = None
    r.motors.serial = object()
    r.controller.heartbeat(SimpleNamespace(data={"session_id": "s1"}))  # estação viva
    r.controller.state = "BUSCA"
    r.navigation_session = "busca-1"
    return r


def passo(r, poses):
    """Roda um passo do seguidor fingindo que a câmera viu `poses`."""
    r._ler_tags_da_camera = lambda: poses
    r._apriltag_last_run = 0.0
    r._run_apriltag_step(time.monotonic())


def test_desligado_por_padrao(monkeypatch, tmp_path):
    monkeypatch.delenv("ROVER_APRILTAG_APPROACH", raising=False)
    monkeypatch.setenv("ROVER_VISITED_TAGS_FILE", str(tmp_path / "v.json"))
    with patch("roboticrover_pi3.main.mqtt.Client"):
        r = RoverMqtt(Config("127.0.0.1", 1883, "t", None, None, 5.0, False))
    assert r._apriltag_enabled is False


def test_busca_aproximacao_e_chegada(rover):
    passo(rover, {7: (0.0, 0.6)})                 # BUSCA: achou a tag 7
    assert rover.controller.state == "APROXIMACAO" and rover.target_tag == 7

    passo(rover, {7: (0.0, 0.6)})                 # longe: manda andar
    esq, dire, _ = rover.motors.set_wheels.call_args.args
    assert esq > 0 and dire > 0

    passo(rover, {7: (0.0, DIST_ALVO)})           # chegou a 15 cm
    assert rover.controller.state != "APROXIMACAO"
    assert 7 in rover.visited_tags


def test_tag_visitada_e_ignorada(rover):
    rover.visited_tags = {7}
    passo(rover, {7: (0.0, 0.6)})
    assert rover.controller.state == "BUSCA"


def test_perde_a_tag_e_freia(rover):
    passo(rover, {7: (0.0, 0.6)})
    passo(rover, {7: (0.0, 0.6)})
    rover.motors.stop.reset_mock()
    rover._apriltag_seguidor.ultima_vez_vista -= 1.0   # sumiu há mais de 0,40 s
    passo(rover, {})
    rover.motors.stop.assert_called()
