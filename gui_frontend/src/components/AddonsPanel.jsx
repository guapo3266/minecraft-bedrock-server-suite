import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import GlassSelect from './GlassSelect';
import { useI18n } from '../i18n.jsx';
import {
  CLAVES_RESOLUCION,
  agruparPorAmbito,
  contarSeveridad,
  filtrarInventario,
  resolucionDe,
  textoVersion
} from '../addonsLogic.js';

const SEVERITY_KEYS = { error: 'addonsSeverityError', aviso: 'addonsSeverityWarning', info: 'addonsSeverityInfo' };

const PACK_STATUS_KEYS = {
  invalid: 'addonsStatusInvalid',
  unreadable: 'addonsStatusUnreadable',
  unsupported: 'addonsStatusUnsupported'
};

export default function AddonsPanel() {
  const { t, lang } = useI18n();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [world, setWorld] = useState('');
  const [kind, setKind] = useState('');
  const [expanded, setExpanded] = useState(null);
  const [showAllDiagnostics, setShowAllDiagnostics] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/addons');
      if (!res.ok) {
        const cuerpo = await res.json().catch(() => ({}));
        throw new Error(cuerpo.detail || res.statusText || `HTTP ${res.status}`);
      }
      setData(await res.json());
    } catch (e) {
      // La pestaña no puede quedarse muda mostrando un inventario vacio: el
      // fallo se presenta con su motivo y boton de reintento.
      setError(String(e.message || e));
      setData(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const vista = useMemo(() => filtrarInventario(data, { world, kind }), [data, world, kind]);
  const conteo = useMemo(() => contarSeveridad(vista?.diagnostics || []), [vista]);
  const grupos = useMemo(() => agruparPorAmbito(vista), [vista]);
  const diagnosticos = useMemo(() => {
    const lista = vista?.diagnostics || [];
    return showAllDiagnostics ? lista : lista.filter((d) => d.severity !== 'info');
  }, [vista, showAllDiagnostics]);

  const mensaje = (d) => (lang === 'es' ? d.message_es : d.message_en);

  if (loading && !data) return <p role="status" className="panel-bar">{t('addonsLoading')}</p>;
  if (error) return <div className="panel-bar">
    <p role="alert" className="feedback error">{t('addonsError', { err: error })}</p>
    <button type="button" className="button primary" onClick={load} disabled={loading}>{t('addonsRetry')}</button>
  </div>;

  const resumen = vista.summary;
  const soportado = vista.supported || {};
  const datos = [
    ['addonsPacks', resumen.packs_total], ['addonsWorlds', resumen.mundos_total],
    ['addonsActiveWorld', vista.active_world || t('addonsUnknown')],
    ['addonsReferences', `${resumen.referencias_resueltas}/${resumen.referencias_total}`],
    ['addonsDiagnostics', `${t('addonsErrors')} ${conteo.error} · ${t('addonsWarnings')} ${conteo.aviso} · ${t('addonsInfo')} ${conteo.info}`]
  ];
  const lista = (titulo, items, fila) => <div>
    <h4>{t(titulo)}</h4>{items.length === 0 ? <p className="muted">{t('addonsNone')}</p> : <ul>{items.map(fila)}</ul>}
  </div>;

  const detalle = (p) => <div className="pack-details">
    {p.description && <p>{p.description}</p>}
    <p className="muted">{t('addonsUuid')}: <span className="mono">{p.header_uuid || t('addonsUnknown')}</span></p>
    <p className="muted">{t('addonsFormatVersion')}: {textoVersion(p.format_version)} · {t('addonsMinEngine')}: {textoVersion(p.min_engine_version)}</p>
    {lista('addonsModules', p.modules, (m) => <li key={m.index}>{m.type || '?'} · {textoVersion(m.version)} · <span className="mono">{m.uuid || '—'}</span></li>)}
    {lista('addonsPackDeps', p.pack_dependencies, (d) => {
      const resolucion = resolucionDe(p, d);
      return <li key={d.index}><span className="mono">{d.uuid || '?'}</span> · {textoVersion(d.version)}
        {resolucion && <> · {t(CLAVES_RESOLUCION[resolucion.status] || 'addonsRefPending')}</>}
        {(resolucion?.world_resolutions || []).filter((r) => r.world !== null).map((r) =>
          <p key={r.world}>{r.world}: {t(CLAVES_RESOLUCION[r.status] || 'addonsRefPending')}</p>)}
      </li>;
    })}
    {lista('addonsScriptDeps', p.script_dependencies, (d) => <li key={d.index}><span className="mono">{d.module_name || '?'}</span> · {d.version || '—'}
      {d.beta && <span className="warning-text"> · beta</span>}</li>)}
    <p className="muted">{t('addonsReferencedBy')}: {p.referenced_by_worlds.join(', ') || t('addonsNone')}</p>
  </div>;

  const pack = (p) => {
    const abierto = expanded === p.id;
    const propios = (vista.diagnostics || []).filter((d) => d.pack === p.id).length;
    return <li key={p.id} className="pack-row">
      <button type="button" className="pack-toggle" onClick={() => setExpanded(abierto ? null : p.id)} aria-expanded={abierto}>
        <ChevronRight size={16} aria-hidden="true" />
        <span className="pack-name">{p.name || t('addonsNoName')}</span><span className="muted">{textoVersion(p.version)}</span>
        <span className="pack-meta">{t(p.kind === 'behavior' ? 'addonsKindBehavior' : 'addonsKindResource')} · {t('addonsOrigin_' + p.origin)} · {p.folder}
          {PACK_STATUS_KEYS[p.status] && <span className="warning-text"> · {t(PACK_STATUS_KEYS[p.status])}</span>}
          {propios > 0 && <span className="warning-text"> · {t(propios === 1 ? 'addonsPackDiagnosticsOne' : 'addonsPackDiagnostics', { count: propios })}</span>}
        </span>
      </button>
      {abierto && detalle(p)}
    </li>;
  };

  return <>
    <dl className="addons-summary">{datos.map(([key, valor]) => <div key={key}><dt>{t(key)}</dt><dd>{valor}</dd></div>)}</dl>
    <div className="workspace">
      <div className="addons-main">
        <div className="addons-filters">
          <label>{t('addonsFilterWorld')}<GlassSelect value={world} onChange={setWorld} label={t('addonsFilterWorld')}
            options={[{ id: '', label: t('filterAll') }, ...(data.worlds || []).map(w => ({ id: w.name, label: w.name }))]} /></label>
          <label>{t('addonsFilterKind')}<GlassSelect value={kind} onChange={setKind} label={t('addonsFilterKind')}
            options={[{ id: '', label: t('filterAll') }, { id: 'behavior', label: t('addonsKindBehavior') }, { id: 'resource', label: t('addonsKindResource') }]} /></label>
          <button type="button" className="button" onClick={load} disabled={loading}>{t(loading ? 'addonsRefreshing' : 'addonsRefresh')}</button>
        </div>
        <div className="panel-scroll">
          {grupos.length === 0 ? <p className="empty-state">{t('addonsNoPacks')}</p>
            : grupos.map(({ scope, packs }) => <section key={scope.id} className="pack-group"><h3>{scope.root} · {packs.length}</h3><ul>{packs.map(pack)}</ul></section>)}
        </div>
      </div>
      <aside className="side-column" aria-label={t('addonsDiagnostics')}>
        <div className="side-heading"><h2>{t('addonsDiagnostics')}</h2>
          <button type="button" className="text-link" onClick={() => setShowAllDiagnostics((v) => !v)}>{t(showAllDiagnostics ? 'addonsHideInfo' : 'addonsShowInfo')}</button></div>
        <p className={vista.complete ? 'muted' : 'warning-text'}>{t(vista.complete ? 'addonsComplete' : 'addonsPartial')}
          {!vista.complete && <>. {t('addonsPartialReasons', { reasons: (vista.partial_reasons || []).join(', ') })}</>}</p>
        {diagnosticos.length === 0 ? <p className="empty-state">{t('addonsNoDiagnostics')}</p>
          : <ul className="diagnostics">{diagnosticos.map((d, i) => <li key={`${d.code}-${d.source_file}-${d.field || ''}-${i}`} className={`diagnostic ${d.severity}`}>
            <p>{mensaje(d)}{!d.determined && <span className="muted"> ({t('addonsNotDetermined')})</span>}</p>
            <p className="diagnostic-head"><span>{t(SEVERITY_KEYS[d.severity] || 'addonsSeverityInfo')} · {d.code}</span><span>{d.source}</span></p>
            <p className="muted">{d.source_file}{d.field ? ` · ${d.field}` : ''}</p>
          </li>)}</ul>}
        {(vista.not_analyzed || []).length > 0 && <div className="side-section">
          <h3>{t('addonsNotAnalyzed')}</h3>
          <ul className="muted break">{vista.not_analyzed.slice(0, 20).map((n) => <li key={`${n.reason_code}-${n.path}`}>{n.path} · {n.reason_code}</li>)}</ul>
        </div>}
        <p className="side-note">{t('addonsSupported', { formats: (soportado.manifest_format_versions || []).join(', ') })}</p>
      </aside>
    </div>
  </>;
}
