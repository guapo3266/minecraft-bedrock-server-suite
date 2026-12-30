# -*- coding: utf-8 -*-
"""Worker de compresión: tope de tiempo, cierre forzado y limpieza de temporales."""
import os
import subprocess
import threading

import auto_backup
import wrapper_backup
import wrapper_backup as wb
import wrapper_events
import wrapper_state as wstate


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · D4: el kill del worker limpia los .tmp huerfanos de inmediato
# ═══════════════════════════════════════════════════════════════════════
def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_kill_worker_limpia_tmp_huerfanos(monkeypatch, tmp_path):
    """D4: _force_kill_compress_process elimina los .tmp que dejo el worker
    muerto (antes quedaban huerfanos hasta el siguiente backup)."""
    import server_wrapper as sw

    fake_bkp = os.path.join(str(tmp_path), "backups")
    os.makedirs(fake_bkp)
    orphan = os.path.join(fake_bkp, "auto_backup_x.zip.tmp")
    _write(orphan, b"parcial")
    monkeypatch.setattr(sw.auto_backup, "BACKUP_DIR", fake_bkp)

    class FakeProc:
        def is_alive(self):
            return True

        def kill(self):
            pass

        def join(self, timeout=None):
            pass

    fp = FakeProc()
    monkeypatch.setattr(wstate, "active_compress_process", fp)
    old_lock = threading.Lock()
    assert old_lock.acquire(blocking=False)
    monkeypatch.setattr(wstate, "backup_ipc_lock", old_lock)

    sw._force_kill_compress_process(fp)
    assert not os.path.exists(orphan), "el .tmp huerfano debio eliminarse"
    assert wstate.backup_ipc_lock is not old_lock
    assert wstate.backup_ipc_lock.acquire(blocking=False)
    wstate.backup_ipc_lock.release()


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · Ronda de revision 2026-08-12: CASO A (timeout de compresion) muerto por
# el shim de join, y races de la GUI (players_online y stdin sin lock)
# ═══════════════════════════════════════════════════════════════════════
def test_worker_timeout_compresion_mata_proceso_y_libera_estado(monkeypatch, tmp_path):
    """CORREGIDO (R2-HIGH): si la compresion excede WORKER_COMPRESSION_TIMEOUT_SEC,
    el worker llega al CASO A y MATA el proceso (kill + limpieza de .tmp +
    lock IPC nuevo). Antes el shim comp_proc.join = wait(timeout) lanzaba
    subprocess.TimeoutExpired (Popen.wait LANZA al vencer; Process.join
    devuelve None): la excepcion caia en el except generico, que reseteaba
    estado y dejaba active_compress_process=None SIN matar al huerfano. El
    huerfano retenia el lock de backups y todos los backups dejaban de
    funcionar hasta que terminara solo (o para siempre, si colgaba)."""
    import server_wrapper as sw

    fake_bkp = os.path.join(str(tmp_path), "backups")
    os.makedirs(fake_bkp)
    orphan_tmp = os.path.join(fake_bkp, "auto_backup_x.zip.tmp")
    _write(orphan_tmp, b"parcial")
    monkeypatch.setattr(sw.auto_backup, "BACKUP_DIR", fake_bkp)

    killed = {"n": 0}

    class FakeCompProc:
        def poll(self):
            return None  # sigue vivo: compresion lenta

        def wait(self, timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired(cmd="backup_worker.py", timeout=timeout)
            return 0

        def kill(self):
            killed["n"] += 1

        def join(self, timeout=None):
            pass

    fake = FakeCompProc()
    monkeypatch.setattr(wrapper_backup.subprocess, "Popen", lambda *a, **k: fake)

    # estado de un ciclo caliente en plena compresion
    with wstate.state_lock:
        prev = (wstate.backup_in_progress, wstate.backup_dispatched, wstate.watchdog_fired,
                wstate.save_query_ready_seen, wstate.backup_cancel_event,
                wstate.snapshot_retry_count, wstate.snapshot_retry_at)
        wstate.backup_in_progress = True
        wstate.backup_dispatched = True
        wstate.watchdog_fired = False
        wstate.save_query_ready_seen = True
        wstate.backup_cancel_event = None
        wstate.snapshot_retry_count = 0
        wstate.snapshot_retry_at = 0.0
    try:
        sw.execute_backup_worker(file_snapshot=[("level.dat", 10)], cancel_event=None)
        assert killed["n"] == 1, "CASO A no mato el proceso de compresion"
        with wstate.state_lock:
            assert wstate.backup_in_progress is False
            assert wstate.backup_dispatched is False
            assert wstate.save_query_ready_seen is False
            assert wstate.watchdog_fired is True
            assert wstate.active_compress_process is None
            assert wstate.last_backup_completed_time != 0
        assert not os.path.exists(orphan_tmp), (
            "el .tmp huerfano debio limpiarse tras el kill"
        )
    finally:
        with wstate.state_lock:
            (wstate.backup_in_progress, wstate.backup_dispatched, wstate.watchdog_fired,
             wstate.save_query_ready_seen, wstate.backup_cancel_event,
             wstate.snapshot_retry_count, wstate.snapshot_retry_at) = prev


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H6 — excepcion inesperada del worker no deja temporales en %TEMP%
# ═══════════════════════════════════════════════════════════════════════
def test_excepcion_worker_limpia_temporales(monkeypatch, tmp_path):
    import wrapper_state as wstate

    tmp = tmp_path / "temp"
    tmp.mkdir()
    monkeypatch.setenv("TEMP", str(tmp))
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", str(tmp_path / "bks"))
    monkeypatch.setattr(wrapper_backup, "_send_command", lambda cmd: None)
    monkeypatch.setattr(wrapper_events, "_emit_event", lambda *a, **k: None)

    class BoomProc:
        """Popen 'exitoso' cuyo poll()/wait() revientan: cae en el except
        general (el unico camino que pre-fix NO limpiaba)."""
        def __init__(self, *a, **k):
            pass

        def poll(self):
            raise RuntimeError("boom simulado")

        def wait(self, timeout=None):
            raise RuntimeError("boom simulado")

    monkeypatch.setattr(wrapper_backup.subprocess, "Popen", BoomProc)
    prev = (wstate.backup_in_progress, wstate.backup_dispatched, wstate.watchdog_fired,
            wstate.save_query_ready_seen, wstate.backup_cancel_event,
            wstate.snapshot_retry_count, wstate.snapshot_retry_at,
            wstate.active_compress_process)
    try:
        wrapper_backup.execute_backup_worker([["level.dat", 10]], cancel_event=None)
        leftovers = sorted(os.listdir(str(tmp)))
        assert leftovers == [], (
            "excepcion general dejo temporales huerfanos en %%TEMP%%: %s" % leftovers
        )
    finally:
        (wstate.backup_in_progress, wstate.backup_dispatched, wstate.watchdog_fired,
         wstate.save_query_ready_seen, wstate.backup_cancel_event,
         wstate.snapshot_retry_count, wstate.snapshot_retry_at,
         wstate.active_compress_process) = prev


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · BAJA-3/4: limpieza tras kill del worker acotada y sin pisar backups ajenos
# ═══════════════════════════════════════════════════════════════════════
class _StdinRoto:
    def write(self, s):
        raise BrokenPipeError("tuberia rota")

    def flush(self):
        pass


class _StdinGraba:
    def __init__(self):
        self.lines = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass


class _FakeProc:
    def __init__(self, roto=False):
        self.stdin = _StdinRoto() if roto else _StdinGraba()

    def poll(self):
        return None


def test_kill_worker_limpieza_omitida_si_otro_backup_retiene_mutex(monkeypatch, tmp_path):
    """La limpieza de .tmp tras el kill va tras el NamedMutex no bloqueante:
    si otro backup (cold de la GUI) esta en curso, no se borra SU .tmp."""
    fake_bkp = os.path.join(str(tmp_path), "backups")
    os.makedirs(fake_bkp)
    orphan = os.path.join(fake_bkp, "auto_backup_x.zip.tmp")
    with open(orphan, "wb") as f:
        f.write(b"de otro backup")

    import server_wrapper as swmod
    monkeypatch.setattr(swmod.auto_backup, "BACKUP_DIR", fake_bkp)

    class _MutexOcupado:
        def acquire(self, timeout_ms=0):
            return False

        def release(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(swmod.wpg, "NamedMutex", _MutexOcupado)

    class _FakeProc:
        def is_alive(self):
            return True

        def kill(self):
            pass

        def join(self, timeout=None):
            pass

    fp = _FakeProc()
    monkeypatch.setattr(wstate, "active_compress_process", fp)
    old_lock = threading.Lock()
    assert old_lock.acquire(blocking=False)
    monkeypatch.setattr(wstate, "backup_ipc_lock", old_lock)

    swmod.wrapper_backup._force_kill_compress_process(fp)
    assert os.path.exists(orphan), "se borro el .tmp de un backup ajeno en curso"
    assert wstate.backup_ipc_lock is not old_lock
    assert wstate.backup_ipc_lock.acquire(blocking=False)
    wstate.backup_ipc_lock.release()


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25 · H1: timeouts escalados con el tamano
# ═══════════════════════════════════════════════════════════════════════
def test_worker_timeout_se_escala_con_el_snapshot(monkeypatch):
    """execute_backup_worker espera al worker con timeout proporcional al
    snapshot: un snapshot de 4 GB no puede usar el 120s fijo (H1)."""
    vistos = {}

    class FakeCompProc:
        def is_alive(self):
            return False

        def join(self, timeout=None):
            vistos["timeout"] = timeout

        def kill(self):
            pass

        def wait(self, timeout=None):
            return 0

    fake = FakeCompProc()
    monkeypatch.setattr(wb.subprocess, "Popen", lambda *a, **k: object())
    monkeypatch.setattr(wb, "_WorkerProcess", lambda proc: fake)

    gb = 1024 ** 3
    wb.execute_backup_worker(file_snapshot=[("db/a.ldb", 4 * gb)], cancel_event=None)

    esperado = wstate.scaled_backup_timeout_sec(4 * gb, wstate.WORKER_COMPRESSION_TIMEOUT_SEC)
    assert vistos["timeout"] == esperado
    assert esperado > wstate.WORKER_COMPRESSION_TIMEOUT_SEC
