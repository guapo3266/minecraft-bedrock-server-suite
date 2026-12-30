# -*- coding: utf-8 -*-
"""Watchdog: reinicio y backup diarios a hora fija, sin repetirse."""
import json
import threading
import time
import types

import pytest

import wrapper_schedule
from gui_backend import supervisor
from gui_backend.services import lifecycle, schedule_config, watchdog
from gui_backend.state import manager


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 2. Watchdog diario: sin reinicio de un arranque fresco ni backup duplicado
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def watchdog_aislado(monkeypatch, tmp_path):
    def preparar(**cfg):
        cfg_path = tmp_path / "schedule_config.json"
        datos = dict(schedule_config.DEFAULTS)
        datos.update(cfg)
        cfg_path.write_text(json.dumps(datos), encoding="utf-8")
        monkeypatch.setattr(schedule_config, "SCHEDULE_PATH", str(cfg_path))
        monkeypatch.setattr(watchdog, "STATE_PATH", str(tmp_path / "schedule_state_gui.json"))
        watchdog._reset_state_for_tests()
        monkeypatch.setattr(manager, "is_running", False)
        monkeypatch.setattr(manager, "start_time", None)
        monkeypatch.setattr(manager, "stop_requested", True)
        logs = []
        monkeypatch.setattr(manager, "add_log", lambda *a, **k: logs.append(a[0]))
        return logs

    yield preparar
    watchdog._reset_state_for_tests()


def _hora(h, m, dia=16):
    return time.mktime((2026, 8, dia, h, m, 0, 0, 0, -1))


def test_reinicio_diario_omitido_si_el_servidor_arranco_despues(watchdog_aislado, monkeypatch):
    logs = watchdog_aislado(daily_restart_time="04:00")
    reinicios = []
    monkeypatch.setattr(lifecycle, "restart_wrapper", lambda: reinicios.append(1))
    # Apagado a las 04:00; el usuario lo arranca a las 09:59 de ese dia.
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(manager, "start_time", _hora(9, 59))

    watchdog._watchdog_tick(now=_hora(10, 0))
    watchdog._watchdog_tick(now=_hora(10, 1))

    assert reinicios == []
    assert watchdog.last_daily_restart_date == "2026-08-16"
    assert any("skipped" in m or "omitido" in m for m in logs), logs


def test_reinicio_diario_sigue_si_el_servidor_ya_corria_a_la_hora(watchdog_aislado, monkeypatch):
    watchdog_aislado(daily_restart_time="04:00")
    reinicios = []
    monkeypatch.setattr(lifecycle, "restart_wrapper", lambda: reinicios.append(1))
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(manager, "start_time", _hora(23, 0, dia=15))  # desde la noche anterior

    watchdog._watchdog_tick(now=_hora(4, 0))
    watchdog._watchdog_tick(now=_hora(4, 1))

    assert reinicios == [1]


def test_backup_diario_en_frio_no_repite_el_del_wrapper(watchdog_aislado, monkeypatch):
    watchdog_aislado(daily_backup_time="04:00")
    frios = []
    monkeypatch.setattr(lifecycle, "cold_backup", lambda trigger: frios.append(trigger))
    # Encendido a las 04:00: el wrapper hizo (y anoto) el backup diario en caliente.
    wrapper_schedule._save_last_daily_backup_date("2026-08-16")

    watchdog._watchdog_tick(now=_hora(22, 0))  # primer tick tras detenerlo

    assert frios == []
    assert watchdog.last_daily_cold_backup_date == "2026-08-16"


def test_backup_diario_en_frio_sigue_si_el_wrapper_no_lo_hizo(watchdog_aislado, monkeypatch):
    watchdog_aislado(daily_backup_time="04:00")
    frios = []
    monkeypatch.setattr(lifecycle, "cold_backup", lambda trigger: frios.append(trigger))
    wrapper_schedule._save_last_daily_backup_date("2026-08-15")

    watchdog._watchdog_tick(now=_hora(22, 0))

    assert frios == ["scheduled"]


def test_launch_wrapper_fija_el_arranque_de_la_sesion_nueva(monkeypatch):
    monkeypatch.setattr(manager, "is_running", False)
    monkeypatch.setattr(manager, "wrapper_process", None)
    monkeypatch.setattr(manager, "start_time", 1.0)  # sesion anterior
    monkeypatch.setattr(manager, "wrapper_exit_event", threading.Event())
    monkeypatch.setattr(manager, "server_stopped_event", threading.Event())
    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", lambda: types.SimpleNamespace(stdin=None))
    monkeypatch.setattr(supervisor, "run_wrapper_thread", lambda *a, **k: None)
    antes = time.time()

    status, _detalle = lifecycle._launch_wrapper()

    assert status == "starting"
    assert manager.start_time >= antes


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-12-29 · 2. Guardar una hora que hoy ya pasó no reinicia
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def encendido_desde_ayer(watchdog_aislado, monkeypatch):
    """Servidor en marcha desde anoche y un watchdog que ya vigila."""
    def preparar(**cfg):
        watchdog_aislado(**cfg)
        monkeypatch.setattr(manager, "is_running", True)
        monkeypatch.setattr(manager, "start_time", _hora(23, 0, dia=15))
        reinicios = []
        monkeypatch.setattr(lifecycle, "restart_wrapper", lambda: reinicios.append(1))
        return reinicios
    return preparar


def _guardar(**cfg):
    ok, _cfg, detalle = schedule_config.save(cfg)
    assert ok, detalle


@pytest.mark.parametrize("antes", [None, "20:00"])
def test_programar_a_las_18_un_reinicio_a_las_4_espera_a_manana(encendido_desde_ayer, antes):
    """Reiniciaba el servidor a los pocos segundos de guardar, con gente dentro."""
    reinicios = encendido_desde_ayer(daily_restart_time=antes)
    watchdog._watchdog_tick(now=_hora(18, 0))
    _guardar(daily_restart_time="04:00")
    for minuto in (0, 1, 30, 59):
        watchdog._watchdog_tick(now=_hora(18, minuto) + 15)
    watchdog._watchdog_tick(now=_hora(23, 59))
    watchdog._watchdog_tick(now=_hora(3, 59, dia=17))
    assert reinicios == []

    watchdog._watchdog_tick(now=_hora(4, 0, dia=17))
    watchdog._watchdog_tick(now=_hora(4, 1, dia=17))
    assert reinicios == [1]


def test_corregir_la_hora_a_una_que_no_ha_llegado_si_reinicia_hoy(encendido_desde_ayer):
    reinicios = encendido_desde_ayer()
    watchdog._watchdog_tick(now=_hora(18, 0))
    _guardar(daily_restart_time="04:00")
    watchdog._watchdog_tick(now=_hora(18, 1))
    _guardar(daily_restart_time="19:00")
    watchdog._watchdog_tick(now=_hora(18, 59))
    assert reinicios == []
    watchdog._watchdog_tick(now=_hora(19, 0))
    assert reinicios == [1]


def test_guardar_justo_antes_de_la_hora_no_pierde_el_reinicio(encendido_desde_ayer):
    reinicios = encendido_desde_ayer()
    watchdog._watchdog_tick(now=_hora(18, 0) + 57)
    _guardar(daily_restart_time="18:01")  # el siguiente vistazo ya es 18:01:02
    watchdog._watchdog_tick(now=_hora(18, 1) + 2)
    assert reinicios == [1]


def test_tras_suspender_el_equipo_el_reinicio_pendiente_se_hace(encendido_desde_ayer):
    """El watchdog no vio pasar la hora: se conserva la recuperación de siempre."""
    reinicios = encendido_desde_ayer(daily_restart_time="04:00")
    watchdog._watchdog_tick(now=_hora(23, 30, dia=15))
    watchdog._watchdog_tick(now=_hora(9, 0))
    assert reinicios == [1]
