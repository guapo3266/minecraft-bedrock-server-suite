import { useState, useEffect } from 'react';
import Sparkline from './Sparkline';
import { useI18n } from '../i18n.jsx';

const RANGES = [1, 6, 24];
const DISK_LOW_GB = 5;

const memory = (gigabytes) => gigabytes >= 1 ? `${gigabytes.toFixed(1)} GB` : `${Math.round(gigabytes * 1024)} MB`;
const percent = (value) => Math.max(0, Math.min(value, 100));

function MetricRow({ label, value, detail, progress, warning = false, children }) {
  return <div className={`data-row ${warning ? 'metric-warning' : ''}`}>
    <strong>{label}</strong><strong className="metric-value">{value}</strong>
    {detail && <p>{detail}</p>}
    <div className="metric-track" aria-hidden="true"><div className="metric-fill" style={{ width: `${percent(progress)}%` }} /></div>
    {children}
  </div>;
}

export default function HardwareMeter({ hardware, running, version }) {
  const { t } = useI18n();
  const ramMb = hardware?.ram_mb || 0;
  const cpuPct = hardware?.cpu_pct || 0;
  const totalRamGb = hardware?.total_ram_gb || 23.6;
  const diskFreeGb = hardware?.disk_free_gb ?? 0;
  const diskTotalGb = hardware?.disk_total_gb ?? 0;
  const diskLow = diskFreeGb < DISK_LOW_GB;

  // Historial persistente (SQLite): opcional, sin él la GUI funciona igual.
  const [range, setRange] = useState(24);
  const [points, setPoints] = useState([]);
  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const res = await fetch(`/api/history/metrics?hours=${range}`);
        const data = await res.json();
        if (!cancelled && Array.isArray(data.points)) setPoints(data.points);
      } catch { /* sin historial no se dibuja la línea */ }
    };
    load();
    const timer = setInterval(load, 60000);
    return () => { cancelled = true; clearInterval(timer); };
  }, [range]);
  const history = (key, name) => {
    const values = points.map((point) => point[key] ?? 0);
    return <Sparkline values={values} label={t('historySummary', { name, hours: range,
      min: Math.min(...values).toFixed(1), max: Math.max(...values).toFixed(1) })} />;
  };

  // "Encendido" lo decide el backend: la RAM medida incluye siempre la propia
  // GUI, así que no puede deducirse de que ramMb valga 0.
  const on = Boolean(running);
  return <section className="side-section" aria-label={t('resourcesLabel')}>
    <div className="side-heading">
      <h2>{t('resourcesLabel')}</h2>
      <div className="history-ranges" role="group" aria-label={t('historyLabel')}>
        {RANGES.map((hours) => <button type="button" key={hours} className="filter-button" aria-pressed={range === hours}
          onClick={() => setRange(hours)}>{hours}h</button>)}
      </div>
    </div>
    <MetricRow label={t('ram')} value={on ? ramMb >= 1024 ? memory(ramMb / 1024) : `${ramMb.toFixed(1)} MB` : t('off')}
      detail={t('ramAvailable', { available: memory(hardware?.system_available_gb || 0) })}
      progress={on ? ramMb / (totalRamGb * 1024) * 100 : 0}>{history('ram_pct', t('ram'))}</MetricRow>
    <MetricRow label={t('cpu')} value={`${(on ? cpuPct : 0).toFixed(1)}%`} progress={on ? cpuPct : 0}>{history('cpu_pct', t('cpu'))}</MetricRow>
    <MetricRow label={t('disk')} value={t('diskFree', { free: diskFreeGb.toFixed(1) })} warning={diskLow}
      detail={`${t('diskOf', { total: diskTotalGb })}${diskLow ? ` · ${t('diskLow')}` : ''}`}
      progress={hardware?.disk_used_pct ?? 0}>{history('disk_used_pct', t('disk'))}</MetricRow>
    <div className="data-row">
      <strong>{t('bdsVersion')}</strong><span className="break">{version || '—'}</span>
      {!version && <p>{t('bdsVersionHint')}</p>}
    </div>
  </section>;
}
