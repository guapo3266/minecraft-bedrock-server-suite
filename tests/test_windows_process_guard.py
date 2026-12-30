# -*- coding: utf-8 -*-
"""Pruebas unitarias de windows_process_guard.py."""
import os
import sys
import subprocess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import windows_process_guard as wpg


def test_installation_hash_determinista():
    h1 = wpg.get_installation_hash("C:\\MyServer")
    h2 = wpg.get_installation_hash("c:\\myserver")
    assert h1 == h2
    assert len(h1) == 16


import threading
import queue

def test_named_mutex_single_instance():
    name = "Test_Mutex_Suite_1"
    m1 = wpg.NamedMutex(name)
    try:
        assert m1.acquire(timeout_ms=100) is True
        
        # En otro hilo, m2 no debe poder adquirirlo mientras m1 lo mantenga
        q = queue.Queue()
        def thread_worker():
            m2 = wpg.NamedMutex(name)
            try:
                q.put(("already_exists", m2.already_exists))
                res = m2.acquire(timeout_ms=50)
                q.put(("acquire", res))
            finally:
                m2.close()

        t = threading.Thread(target=thread_worker)
        t.start()
        t.join(timeout=2)

        results = dict(q.get_nowait() for _ in range(q.qsize()))
        assert results["already_exists"] is True
        assert results["acquire"] is False
    finally:
        m1.close()


def test_named_mutex_context_manager():
    name = "Test_Mutex_Suite_Ctx"
    with wpg.NamedMutex(name) as m1:
        assert m1.already_exists is False
        q = queue.Queue()
        def thread_worker():
            m2 = wpg.NamedMutex(name)
            try:
                res = m2.acquire(timeout_ms=10)
                q.put(res)
            finally:
                m2.close()
        t = threading.Thread(target=thread_worker)
        t.start()
        t.join(timeout=2)
        assert q.get_nowait() is False

    # Tras salir del contexto, otro hilo sí puede adquirirlo
    q2 = queue.Queue()
    def thread_worker_2():
        m3 = wpg.NamedMutex(name)
        try:
            res = m3.acquire(timeout_ms=100)
            q2.put(res)
        finally:
            m3.close()
    t2 = threading.Thread(target=thread_worker_2)
    t2.start()
    t2.join(timeout=2)
    assert q2.get_nowait() is True


def test_job_object_assigns_to_process():
    if sys.platform != "win32":
        pytest.skip("Solo Windows soporta Job Objects")

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
    try:
        h_job = wpg.create_job_object_for_process(proc.pid)
        assert h_job is not None
        wpg.close_job_object(h_job)
    finally:
        proc.terminate()
        proc.wait()


def test_job_object_kills_child_process_on_close():
    if sys.platform != "win32":
        pytest.skip("Solo Windows soporta Job Objects")

    import time
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        h_job = wpg.create_job_object_for_process(proc.pid)
        assert h_job is not None
        assert proc.poll() is None, "El proceso debe seguir vivo tras asignarlo"

        # Cerrar el Job Object debe forzar la terminación por JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        wpg.close_job_object(h_job)

        dead = False
        t_end = time.time() + 3.0
        while time.time() < t_end:
            if proc.poll() is not None:
                dead = True
                break
            time.sleep(0.05)

        assert dead is True, "El subproceso debió morir al cerrarse el Job Object"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H2 — guard de arranque del wrapper SOLO por adquisicion
# ═══════════════════════════════════════════════════════════════════════
def test_named_mutex_abierto_sin_adquirir_no_bloquea_arranque():
    """Comportamiento semantico que justifica H2: un segundo NamedMutex sobre
    el mismo nombre PUEDE adquirir si el primero solo abrio el handle (patrón
    sonda) y no lo retiene; solo un titular que retiene bloquea el acquire.
    El retenedor corre en OTRO hilo: los mutex de Windows son reentrantes por
    hilo y en el mismo hilo siempre adquiririan."""
    import threading
    import windows_process_guard as wpg
    name = "BDS_Wrapper_H2_regression_test"
    a = wpg.NamedMutex(name)          # abre el objeto SIN adquirir (sonda)
    b = wpg.NamedMutex(name)          # lo que haria el guard del wrapper
    try:
        assert b.already_exists is True, "precondicion: el objeto ya existe"
        assert b.acquire(timeout_ms=100) is True, (
            "no se puede adquirir un mutex solo ABIERTO: si esto falla, el "
            "guard por-existencia era el unico filtro y habia que quitarlo"
        )
        b.release()
    finally:
        a.close(); b.close()
    # control: un retenedor real (otro hilo) si bloquea
    acquired = threading.Event()
    release = threading.Event()

    def holder():
        m = wpg.NamedMutex(name)
        m.acquire(timeout_ms=100)
        acquired.set()
        release.wait(timeout=5)
        m.release(); m.close()

    t = threading.Thread(target=holder)
    t.start()
    assert acquired.wait(timeout=2), "el holder no adquirio"
    try:
        d = wpg.NamedMutex(name)
        try:
            assert d.acquire(timeout_ms=100) is False, (
                "el acquire debe fallar ante un titular real reteniendo"
            )
        finally:
            d.close()
    finally:
        release.set()
        t.join(timeout=5)


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 8. CLI de restauracion: el wrapper vivo veta aunque BDS no corra
# ═══════════════════════════════════════════════════════════════════════
@pytest.mark.skipif(os.name != "nt", reason="mutex nombrado de Windows")
def test_sonda_de_mutex_detecta_un_titular_real():
    nombre = "BDS_Wrapper_revision_2026_10_20_" + os.urandom(4).hex()
    tomado, soltar = threading.Event(), threading.Event()

    def titular():
        # Otro hilo: los mutex de Windows son reentrantes en el mismo hilo.
        mutex = wpg.NamedMutex(nombre)
        try:
            if mutex.acquire(timeout_ms=1000):
                tomado.set()
                soltar.wait(5)
        finally:
            mutex.close()

    hilo = threading.Thread(target=titular, daemon=True)
    hilo.start()
    assert tomado.wait(5)
    try:
        assert wpg.mutex_held_by_other(nombre) is True
    finally:
        soltar.set()
        hilo.join(5)
    assert wpg.mutex_held_by_other(nombre) is False


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L4. Mutex que existe pero no se puede abrir (titular elevado)
# ═══════════════════════════════════════════════════════════════════════
_TITULAR_RESTRICTIVO = r'''
import ctypes, sys
from ctypes import wintypes
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)

class SA(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]

sd = ctypes.c_void_p()
# Solo SYSTEM: como el mutex de un wrapper que corre elevado o como servicio.
if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:(A;;GA;;;SY)", 1, ctypes.byref(sd), None):
    sys.exit(2)
sa = SA(ctypes.sizeof(SA), sd, False)
k32.CreateMutexW.restype = wintypes.HANDLE
if not k32.CreateMutexW(ctypes.byref(sa), True, sys.argv[1]):
    sys.exit(3)
print("listo", flush=True)
sys.stdin.read()
'''


def test_l4_mutex_inaccesible_cuenta_como_ocupado(tmp_path):
    nombre = "BDS_Test_L4_" + os.urandom(6).hex()
    script = tmp_path / "titular.py"
    script.write_text(_TITULAR_RESTRICTIVO, encoding="utf-8")
    with subprocess.Popen([sys.executable, str(script), "Local\\" + nombre],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as titular:
        try:
            assert titular.stdout.readline().strip() == b"listo"
            sonda = wpg.NamedMutex(nombre)
            try:
                assert not sonda.handle and sonda.open_error == 5  # ERROR_ACCESS_DENIED
                assert sonda.acquire(timeout_ms=0) is False  # antes: True (fallaba en abierto)
            finally:
                sonda.close()
            assert wpg.mutex_held_by_other(nombre) is True
        finally:
            titular.stdin.close()
            titular.wait(timeout=30)


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-12-29 · 3. Cerrar la ventana de consola con la X
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def aviso_de_cierre(monkeypatch):
    monkeypatch.setattr(wpg, "_close_callback", None)
    llamadas = []
    return llamadas


def test_el_cierre_de_la_ventana_avisa_una_sola_vez(aviso_de_cierre):
    assert wpg.on_console_close(lambda: aviso_de_cierre.append(1)) is True
    for evento in (0, 1):  # Ctrl+C y Ctrl+Break siguen su camino de siempre
        assert wpg._on_console_event(evento) is False
    assert aviso_de_cierre == []
    for evento in (2, 6):  # la X y, detrás, el apagado del equipo
        assert wpg._on_console_event(evento) is False
    assert aviso_de_cierre == [1]


def test_el_aviso_de_cierre_se_retira_y_no_propaga_errores(aviso_de_cierre):
    wpg.on_console_close(lambda: aviso_de_cierre.append(1))
    wpg.on_console_close(None)
    assert wpg._on_console_event(2) is False
    assert aviso_de_cierre == []

    def roto():
        raise OSError("tubería rota")

    wpg.on_console_close(roto)
    assert wpg._on_console_event(2) is False


def test_el_relevo_hereda_el_job_y_mantiene_vivo_el_proceso():
    """Con procesos reales: al desaparecer el job del padre, el proceso sigue
    vivo porque lo retiene el relevo; si no termina a tiempo, el relevo lo mata."""
    servidor = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                creationflags=subprocess.CREATE_NO_WINDOW)
    raiz = os.path.dirname(os.path.abspath(wpg.__file__))
    codigo = ("import sys, windows_process_guard as w; "
              "sys.exit(7 if w.wait_process_or_kill_job(int(sys.argv[1]), int(sys.argv[2]), 2) else 5)")
    try:
        job = wpg.create_job_object_for_process(servidor.pid)
        assert job
        relevo = wpg.spawn_with_handles(
            [sys.executable, "-c", codigo, str(int(servidor._handle)), str(int(job))],
            [servidor._handle, job], cwd=raiz)
        wpg.close_job_object(job)  # lo que pasa al morir el wrapper
        with pytest.raises(subprocess.TimeoutExpired):
            servidor.wait(timeout=1)
        assert relevo.wait(timeout=20) == 5
        assert servidor.wait(timeout=5) == 1
    finally:
        if servidor.poll() is None:
            servidor.kill()
            servidor.wait()
