# -*- coding: utf-8 -*-
"""windows_process_guard.py — Coordinación de procesos y Job Objects en Windows.

Proporciona utilidades ligeras con ctypes estándar (sin dependencias externas):
1. NamedMutex: Mutex nombrado de Windows para evitar múltiples instancias del
   wrapper o coordinar backups entre procesos independientes.
2. Job Objects: Job Object con JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE para asegurar
   que bedrock_server.exe muera si el wrapper o la GUI son terminados de forma abrupta.
3. Cierre de la ventana de consola: aviso al wrapper y relevo a otro proceso.
"""
import os
import subprocess
import sys
import time
import hashlib
import ctypes
import threading
from contextlib import contextmanager
from ctypes import wintypes

from console_lang import L

if sys.platform == "win32":
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:
    kernel32 = None

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x00000102
WAIT_ABANDONED = 0x00000080
INFINITE = 0xFFFFFFFF

# Constantes de Job Object
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryLimit", ctypes.c_size_t),
        ("PeakJobMemoryLimit", ctypes.c_size_t),
    ]


def get_installation_hash(base_dir: str) -> str:
    """Hash SHA256 corto y determinista de la ruta base de la instalación."""
    norm = os.path.abspath(base_dir).lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


class NamedMutex:
    """Mutex nombrado de Windows para exclusión mutua inter-proceso."""

    def __init__(self, name: str):
        self.name = f"Local\\{name}"
        self.handle = None
        self.already_exists = False
        self.open_error = 0  # GetLastError si CreateMutexW fallo
        self._owned = False
        if kernel32:
            self.handle = kernel32.CreateMutexW(None, False, self.name)
            err = ctypes.get_last_error()
            if self.handle:
                self.already_exists = (err == ERROR_ALREADY_EXISTS)
            else:
                self.open_error = err

    def acquire(self, timeout_ms: int = 0) -> bool:
        """Intenta adquirir el mutex. timeout_ms < 0 espera indefinidamente.

        Si CreateMutexW fallo, el objeto existe pero no se puede abrir (lo tiene
        un proceso elevado: ERROR_ACCESS_DENIED) o el nombre esta tomado por
        otro tipo de objeto. Antes eso devolvia True y la exclusion fallaba en
        abierto: una GUI sin elevar no veia el wrapper elevado y dejaba lanzar
        otro sobre el mismo mundo (2026-10-21). Ahora es "ocupado". Sin
        kernel32 (fuera de Windows) no hay mutex que respetar.
        """
        if not kernel32:
            self._owned = True
            return True
        if not self.handle:
            return False
        timeout = INFINITE if timeout_ms < 0 else int(timeout_ms)
        res = kernel32.WaitForSingleObject(self.handle, wintypes.DWORD(timeout))
        if res in (WAIT_OBJECT_0, WAIT_ABANDONED):
            self._owned = True
            return True
        return False

    def release(self):
        """Libera el mutex si fue adquirido."""
        if self.handle and kernel32 and self._owned:
            try:
                kernel32.ReleaseMutex(self.handle)
            except Exception:
                pass
            finally:
                self._owned = False

    def close(self):
        """Cierra el handle del mutex."""
        self.release()
        if self.handle and kernel32:
            try:
                kernel32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None

    def __enter__(self):
        self.acquire(timeout_ms=-1)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()


def wrapper_mutex_name(base_dir: str) -> str:
    """Nombre del mutex que retiene el wrapper de la instalacion `base_dir`."""
    return f"BDS_Wrapper_{get_installation_hash(base_dir)}"


def mutex_held_by_other(name: str, attempts: int = 2, retry_delay_sec: float = 0.05) -> bool:
    """True si OTRO proceso (u otro hilo) RETIENE el mutex `name`.

    Sondeo por ADQUISICION, nunca por existencia: cualquier sonda ajena tiene
    el objeto abierto un instante sin retenerlo, y por-existencia daba falsos
    "ya existe". Un acquire que sigue fallando tras un reintento corto indica
    un titular real. Fuente unica de la regla: la usan la sonda de la GUI
    (external_probe) y la restauracion por consola (restore_backup).
    """
    probe = NamedMutex(name)
    try:
        for _attempt in range(attempts):
            if probe.acquire(timeout_ms=0):
                probe.release()
                return False
            time.sleep(retry_delay_sec)
        return True
    finally:
        probe.close()


def installation_ops_mutex_name(base_dir: str) -> str:
    """Mutex de las operaciones que reescriben archivos de la instalacion."""
    return f"BDS_Ops_{get_installation_hash(base_dir)}"


class InstallationBusy(RuntimeError):
    """Otro proceso esta restaurando, actualizando o recuperando la instalacion."""


# Margen de espera: una sonda ajena (installation_busy_by_other) retiene el
# mutex microsegundos; una operacion real lo retiene segundos o minutos.
_OPS_TIMEOUT_MS = 2000
_local_ops = {}  # nombre del mutex -> operaciones de ESTE proceso en curso
_local_ops_lock = threading.Lock()


@contextmanager
def installation_operation(base_dir: str, timeout_ms=None):
    """Exclusion entre procesos para modificar archivos de la instalacion.

    La toman el restore (GUI y CLI), aplicar o revertir BDS y las
    recuperaciones de arranque (GUI y wrapper). Sin ella, el recovery de una
    segunda GUI, del wrapper o de la CLI trataba como interrumpida la
    operacion en curso de otro proceso: borraba el staging de un restore o
    revertia a mitad una actualizacion de BDS (2026-10-20). El mutex de
    Windows pertenece al hilo: se adquiere y se libera en el mismo hilo.
    Lanza InstallationBusy si otro proceso (u otro hilo) la retiene.
    """
    name = installation_ops_mutex_name(base_dir)
    mutex = NamedMutex(name)
    try:
        if not mutex.acquire(timeout_ms=_OPS_TIMEOUT_MS if timeout_ms is None else timeout_ms):
            raise InstallationBusy(L(
                "Otra operación está modificando esta instalación (restauración, actualización de BDS o recuperación en curso). Inténtalo cuando termine.",
                "Another operation is modifying this installation (restore, BDS update or recovery in progress). Try again when it finishes.",
            ))
        with _local_ops_lock:
            _local_ops[name] = _local_ops.get(name, 0) + 1
        try:
            yield
        finally:
            with _local_ops_lock:
                _local_ops[name] -= 1
                if not _local_ops[name]:
                    del _local_ops[name]
    finally:
        mutex.close()


def installation_busy_by_other(base_dir: str) -> bool:
    """True si OTRO proceso tiene en curso una operacion sobre la instalacion.

    Las operaciones de este mismo proceso (p. ej. el restore de la propia GUI
    en un hilo del threadpool) no cuentan: la sonda de instancias externas no
    debe vetarse a si misma.
    """
    name = installation_ops_mutex_name(base_dir)
    with _local_ops_lock:
        if _local_ops.get(name):
            return False
    return mutex_held_by_other(name)


def create_job_object_for_process(process_handle_or_pid) -> wintypes.HANDLE:
    """Crea un Job Object con KILL_ON_JOB_CLOSE y le asigna el proceso dado."""
    if not kernel32:
        return None
    h_job = kernel32.CreateJobObjectW(None, None)
    if not h_job:
        return None

    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    size = ctypes.sizeof(info)

    ok = kernel32.SetInformationJobObject(
        h_job,
        JobObjectExtendedLimitInformation,
        ctypes.byref(info),
        size,
    )
    if not ok:
        kernel32.CloseHandle(h_job)
        return None

    h_proc = None
    close_proc = False
    if isinstance(process_handle_or_pid, int):
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_TERMINATE = 0x0001
        h_proc = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, process_handle_or_pid)
        close_proc = True
    else:
        h_proc = getattr(process_handle_or_pid, "_handle", None) or process_handle_or_pid

    if not h_proc:
        kernel32.CloseHandle(h_job)
        return None

    try:
        ok_assign = kernel32.AssignProcessToJobObject(h_job, h_proc)
    finally:
        if close_proc and h_proc:
            kernel32.CloseHandle(h_proc)

    if not ok_assign:
        kernel32.CloseHandle(h_job)
        return None

    return h_job


def close_job_object(h_job):
    """Cierra el handle del Job Object de Windows."""
    if h_job and kernel32:
        try:
            kernel32.CloseHandle(h_job)
        except Exception:
            pass


# ── Cierre de la ventana de consola ──────────────────────────────────
# Cerrar la ventana, cerrar sesion y apagar el equipo (SetConsoleCtrlHandler).
_CLOSE_EVENTS = (2, 5, 6)
_close_callback = None
_close_handler = None  # referencia viva: ctypes no retiene el callback


def _on_console_event(event):
    """Handler de consola. Siempre False: el sistema termina el proceso al volver."""
    global _close_callback
    if event in _CLOSE_EVENTS and _close_callback is not None:
        callback, _close_callback = _close_callback, None  # una sola vez
        try:
            callback()
        except Exception as e:
            print(L(f"[Wrapper] Error al cerrar la ventana: {e}", f"[Wrapper] Error while closing the window: {e}"))
    return False


def on_console_close(callback):
    """Llama a `callback()` si se cierra la ventana (la X). None lo retira.

    Windows espera unos 5 s a que vuelva y despues mata el proceso: lo que
    tarde mas va en otro proceso (spawn_with_handles). Devuelve True si el
    aviso quedo registrado.
    """
    global _close_callback, _close_handler
    _close_callback = callback
    if not kernel32 or _close_handler is not None:
        return _close_handler is not None
    handler = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)(_on_console_event)
    if kernel32.SetConsoleCtrlHandler(handler, True):
        _close_handler = handler
    return _close_handler is not None


def spawn_with_handles(args, handles, cwd):
    """Lanza `args` sin ventana y con copia de `handles` (mismos valores).

    El hijo tiene su propia consola oculta, asi que sobrevive al cierre de la
    ventana de este proceso. Heredar el handle del Job Object lo mantiene
    abierto: el proceso que contiene no muere con este.
    """
    startup = subprocess.STARTUPINFO()
    startup.lpAttributeList = {"handle_list": [int(h) for h in handles]}
    for handle in handles:
        os.set_handle_inheritable(int(handle), True)
    return subprocess.Popen(
        args, cwd=cwd, startupinfo=startup,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def wait_process_or_kill_job(process_handle, h_job, timeout_sec):
    """Espera a que termine el proceso; si no, termina su Job Object.

    True si termino solo. Recibe handles heredados (spawn_with_handles).
    """
    process_handle, h_job = wintypes.HANDLE(process_handle), wintypes.HANDLE(h_job)
    if kernel32.WaitForSingleObject(process_handle, wintypes.DWORD(int(timeout_sec * 1000))) == WAIT_OBJECT_0:
        return True
    kernel32.TerminateJobObject(h_job, 1)
    kernel32.WaitForSingleObject(process_handle, wintypes.DWORD(5000))
    return False
