import { useEffect, useMemo, useRef, useState } from 'react';
import GlassSelect from './GlassSelect';
import { Feedback } from './DialogParts';
import { FIELDS } from '../propsFields';
import { useI18n } from '../i18n.jsx';
import { pasoMaximo, ultimoPaso } from '../setupLogic';

// Subconjunto de campos para el setup inicial (los esenciales de primera puesta en marcha)
const WIZARD_KEYS = ['server-name', 'gamemode', 'difficulty', 'server-port', 'max-players'];

// Defaults de BDS cuando el campo viene vacio (instalacion nueva sin archivo):
// el usuario puede cambiarlos, pero sin ellos un campo vacio seria rechazado
// por la validacion del backend ("debe ser un entero").
const WIZARD_DEFAULTS = {
  'gamemode': 'survival',
  'difficulty': 'easy',
  'server-port': '19132',
  'max-players': '10'
};

// ── Detección del fin de la instalación ──────────────────────────────────
// El backend reporta el desenlace por logs "[Setup] ..." en ES/EN
// (gui_backend/routers/setup.py, hilo do_install):
//   éxito:   "[Setup] BDS instalado correctamente (v...)" / "BDS installed successfully"
//   fallo:   "[Setup] No se pudo completar la instalacion..." / "The installation could not be completed..."
//   excepción: "[Setup] Error durante la instalacion: ..." / "Error during installation: ..."
// Matchers centralizados y documentados: si el backend cambia la redacción,
// basta con actualizar estas constantes (antes eran literales en línea).
const INSTALL_SUCCESS_MATCHERS = ['instalado correctamente', 'installed successfully'];
const INSTALL_FAILURE_MATCHERS = ['No se pudo completar', 'could not be completed', 'Error durante', 'Error during'];

// Fallback cuando el WS no conecta (los logs no llegan): el contrato expone
// GET /api/setup_status → {"required", "bds_installed"} (docs/API_CONTRACT.md)
// y bds_installed pasa a true en cuanto bedrock_server.exe existe en disco.
const INSTALL_STATUS_ENDPOINT = '/api/setup_status';
const INSTALL_POLL_MS = 5000;
// Sin confirmación en este tiempo se avisa "sigue en progreso" con
// comprobación/reintento MANUAL (la instalación nunca se relanza sola).
const INSTALL_SLOW_NOTICE_MS = 90000;

export default function SetupWizard({ bdsInstalled, logs, onDone }) {
  const { t, lang, setLang } = useI18n();
  const [step, setStep] = useState(1);
  const [values, setValues] = useState({});
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveResult, setSaveResult] = useState(null);
  const [installed, setInstalled] = useState(!!bdsInstalled);
  const [installing, setInstalling] = useState(false);
  const [installResult, setInstallResult] = useState(null);
  const [installSlow, setInstallSlow] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [completeError, setCompleteError] = useState(null);
  // Watermark de ids de log: el fin de la instalacion solo se detecta por
  // logs NUEVOS (id > marca del intento actual). Sin esto, un reintento tras
  // un fallo re-leia el log de error del intento ANTERIOR (replayeado por el
  // init del WS) y se marcaba como fallado al instante; si el reintento
  // terminaba bien, 'installed' jamas pasaba a true y el wizard quedaba
  // atascado en el paso 2.
  const installStartIdRef = useRef(0);

  // Precarga de los valores actuales de server.properties (vacio en instalacion nueva).
  // Los campos sin valor toman el default de BDS (WIZARD_DEFAULTS): un valor
  // vacio en port/max-players seria rechazado por la validacion del backend.
  useEffect(() => {
    (async () => {
      try {
        const res = await fetch('/api/server_properties');
        const data = await res.json();
        if (data.fields) {
          const vals = { ...data.fields };
          Object.entries(WIZARD_DEFAULTS).forEach(([k, v]) => {
            if (!vals[k]) vals[k] = v;
          });
          setValues(vals);
        }
      } catch (e) {
        console.error(e);
      }
    })();
  }, []);

  const setupLogs = useMemo(
    () => logs.filter((l) => (l.text || '').includes('[Setup]')).slice(-60),
    [logs]
  );

  // El fin de la instalacion se detecta por los logs del backend ([Setup] ...)
  // SOLO los posteriores al inicio del intento en curso (ver installStartIdRef).
  // Matchers centralizados en INSTALL_SUCCESS/FAILURE_MATCHERS.
  useEffect(() => {
    if (!installing) return;
    const texts = setupLogs
      .filter((l) => typeof l.id === 'number' && l.id > installStartIdRef.current)
      .map((l) => l.text);
    if (texts.some((x) => INSTALL_SUCCESS_MATCHERS.some((m) => x.includes(m)))) {
      setInstalled(true);
      setInstalling(false);
      setInstallResult({ ok: true, message: t('setupInstallOk') });
    } else if (texts.some((x) => INSTALL_FAILURE_MATCHERS.some((m) => x.includes(m)))) {
      setInstalling(false);
      setInstallResult({ ok: false, message: t('setupInstallError') });
    }
  }, [setupLogs, installing, t]);

  // Fallback sin logs (WS sin conectar / logs perdidos): se sondea
  // GET /api/setup_status y se considera completada cuando bds_installed
  // pasa a true (el ejecutable ya existe en disco). Si en
  // INSTALL_SLOW_NOTICE_MS no hay confirmacion por ningun canal, se avisa
  // "sigue en progreso" con comprobacion/reintento manual (nunca automatico).
  useEffect(() => {
    if (!installing) return;
    let cancelled = false;

    const checkStatus = async () => {
      try {
        const res = await fetch(INSTALL_STATUS_ENDPOINT);
        if (!res.ok) return;
        const data = await res.json();
        if (!cancelled && data.bds_installed) {
          setInstalled(true);
          setInstalling(false);
          setInstallResult({ ok: true, message: t('setupInstallOk') });
        }
      } catch {
        // sin backend ahora mismo: se reintenta en el siguiente tick
      }
    };

    checkStatus();
    const pollTimer = setInterval(checkStatus, INSTALL_POLL_MS);
    const slowTimer = setTimeout(() => {
      if (!cancelled) setInstallSlow(true);
    }, INSTALL_SLOW_NOTICE_MS);
    return () => {
      cancelled = true;
      clearInterval(pollTimer);
      clearTimeout(slowTimer);
    };
  }, [installing, t]);

  const setValue = (key, v) => setValues((prev) => ({ ...prev, [key]: v }));

  const handleSave = async () => {
    setSaving(true);
    setSaveResult(null);
    try {
      const res = await fetch('/api/server_properties', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ values })
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setSaved(true);
        setSaveResult({ ok: true, message: t('setupSaved') });
      } else {
        setSaveResult({ ok: false, message: data.detail || res.statusText });
      }
    } catch (e) {
      setSaveResult({ ok: false, message: String(e) });
    } finally {
      setSaving(false);
    }
  };

  const handleInstall = async () => {
    installStartIdRef.current = logs.reduce(
      (m, l) => (typeof l.id === 'number' && l.id > m ? l.id : m),
      0
    );
    setInstalling(true);
    setInstallResult(null);
    setInstallSlow(false);
    setCompleteError(null);
    try {
      const res = await fetch('/api/setup/install_bds', { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setInstalling(false);
        setInstallResult({ ok: false, message: data.detail || data.message || t('setupInstallError') });
      } else if (data.status === 'busy') {
        // Otra operacion tiene el op_lock (puede ser la propia instalacion en
        // curso si el usuario reintentó): se muestra el aviso pero se MANTIENE
        // la observacion de logs/estado en vez de dar el intento por muerto.
        setInstallResult({ ok: false, message: data.message || t('setupInstallError') });
      }
      // install_dispatched: installing sigue en true hasta que el log o el
      // fallback de estado confirmen el fin
    } catch (e) {
      setInstalling(false);
      setInstallResult({ ok: false, message: String(e) });
    }
  };

  // Comprobacion manual del fallback de estado (sin relanzar la instalacion)
  const handleCheckInstallStatus = async () => {
    try {
      const res = await fetch(INSTALL_STATUS_ENDPOINT);
      if (!res.ok) throw new Error(res.statusText || `HTTP ${res.status}`);
      const data = await res.json();
      if (data.bds_installed) {
        setInstalled(true);
        setInstalling(false);
        setInstallSlow(false);
        setInstallResult({ ok: true, message: t('setupInstallOk') });
      } else {
        // sigue en curso: se mantiene el aviso "en progreso"
        setInstallResult({ ok: false, message: t('setupInstallSlow') });
      }
    } catch (e) {
      setInstallResult({ ok: false, message: t('setupNetError') + ` (${String(e)})` });
    }
  };

  const handleComplete = async () => {
    // Pre-chequeo local (defensa: los indicadores ya no dejan llegar aqui sin
    // BDS): vuelve al paso de instalacion con el aviso visible.
    if (!installed) {
      setCompleteError(t('setupNeedInstall'));
      setStep(2);
      return;
    }
    setCompleting(true);
    setCompleteError(null);
    try {
      const res = await fetch('/api/setup/complete', { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        onDone();
      } else {
        setCompleteError(data.detail || t('setupCompleteError'));
        setStep(ultimoPaso(bdsInstalled));
      }
    } catch {
      setCompleteError(t('setupNetError'));
      setStep(ultimoPaso(bdsInstalled));
    } finally {
      setCompleting(false);
    }
  };

  const busy = installing || completing || saving;
  const maxStep = pasoMaximo({ saved, installed, bdsInstalled: !!bdsInstalled });
  const lastStep = ultimoPaso(bdsInstalled);
  const steps = ['setupStepConfig', ...(bdsInstalled ? [] : ['setupStepInstall']), 'setupStepFinish'];
  const wizardFields = FIELDS.filter((f) => WIZARD_KEYS.includes(f.key));

  return <div className="setup-panel">
    <h1>{t('setupTitle')}</h1>
    <ol className="step-list">
      {steps.map((key, index) => <li key={key}><button type="button" aria-current={step === index + 1 ? 'step' : undefined}
        disabled={busy || index + 1 > maxStep} onClick={() => setStep(index + 1)}>{index + 1}. {t(key)}</button></li>)}
    </ol>
    {/* Fuera de los pasos: "Finalizar" puede devolver a otro paso y el aviso
        antes solo existía en el paso final (no se veía nunca). */}
    {completeError && <p role="alert" className="feedback error">{completeError}</p>}

    {/* ── Paso 1: Configuración ── */}
    {step === 1 && <div className="step-body">
      <div>
        <div className="settings-field">
          <label htmlFor="setup-language">{t('setupLangLabel')}</label>
          <GlassSelect id="setup-language" label={t('setupLangLabel')} value={lang} onChange={setLang}
            options={[{ id: 'es', label: 'Español' }, { id: 'en', label: 'English' }]} />
        </div>
        {wizardFields.map((f) => <div key={f.key} className="settings-field">
          <label htmlFor={`setup-${f.key}`}>{t(f.label)}</label>
          {f.type === 'select' ? <GlassSelect id={`setup-${f.key}`} label={t(f.label)} value={values[f.key] || ''}
            onChange={value => setValue(f.key, value)} options={f.options.map(value => ({ id: value, label: value }))} />
            : <input id={`setup-${f.key}`} type={f.type === 'number' ? 'number' : 'text'} autoComplete="off" min={f.min} max={f.max}
              value={values[f.key] || ''} onChange={(e) => setValue(f.key, e.target.value)} className="settings-input" />}
        </div>)}
      </div>
      <div className="setup-actions">
        <button type="button" className={`button ${saved ? '' : 'primary'}`} onClick={handleSave} disabled={saving}>{t(saving ? 'saving' : 'setupSaveConfig')}</button>
        {!saved && !saveResult && <p className="muted">{t('setupNextHint')}</p>}
        <Feedback result={saveResult} />
      </div>
    </div>}

    {/* ── Paso 2: Instalar BDS (solo instalaciones sin ejecutable) ── */}
    {step === 2 && !bdsInstalled && <div className="step-body">
      <p>{t('setupBdsMissing')}</p>
      <div className="setup-actions">
        <button type="button" className={`button ${installed ? '' : 'primary'}`} onClick={handleInstall} disabled={installing || installed}>
          {t(installing ? 'setupInstalling' : installed ? 'setupBdsPresent' : 'setupInstall')}</button>
      </div>
      <Feedback result={installResult} />
      {/* Sin confirmación tras INSTALL_SLOW_NOTICE_MS: "sigue en progreso" +
          comprobación/reintento MANUAL (nunca se relanza desde aquí solo) */}
      {installing && installSlow && <div role="status">
        <p className="warning-text">{t('setupInstallSlow')}</p>
        <div className="setup-actions">
          <button type="button" className="button" onClick={handleCheckInstallStatus}>{t('setupCheckStatus')}</button>
          <button type="button" className="button" onClick={handleInstall}>{t('setupInstallRetry')}</button>
        </div>
      </div>}
      {setupLogs.length > 0 && <div className="setup-log" role="log" aria-label={t('setupInstallProgress')} tabIndex={0}>
        {setupLogs.map((l) => <div key={l.id ?? `${l.time}-${l.text}`}>{l.time} {l.text}</div>)}
      </div>}
    </div>}

    {/* ── Paso final ── */}
    {step === lastStep && <div className="step-body"><p>{t('setupFinalText')}</p></div>}

    <div className="step-footer">
      {step > 1 && <button type="button" className="button" onClick={() => setStep(step - 1)} disabled={busy}>{t('setupBack')}</button>}
      {step < lastStep ? <button type="button" className={`button ${step < maxStep ? 'primary' : ''}`} onClick={() => setStep(step + 1)}
        disabled={busy || step >= maxStep}>{t('setupNext')}</button>
        : <button type="button" className="button primary" onClick={handleComplete} disabled={busy}>{t(completing ? 'setupCompleting' : 'setupCompleteButton')}</button>}
    </div>
  </div>;
}
