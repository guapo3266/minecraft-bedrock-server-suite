import { useState, useEffect } from 'react';
import Modal from './Modal';
import { DialogHeading, Feedback, Switch } from './DialogParts';
import { useI18n } from '../i18n.jsx';

export default function ScheduleModal({ isOpen, onClose, config }) {
  const { t } = useI18n();
  const [values, setValues] = useState({});
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null); // { ok, message }

  // Hora vacia = null (sin hora fijada); se normaliza en ambos sentidos
  useEffect(() => {
    if (isOpen && config) {
      setValues({
        ...config,
        daily_backup_time: config.daily_backup_time || '',
        daily_restart_time: config.daily_restart_time || ''
      });
      setResult(null);
    }
  }, [isOpen, config]);

  if (!isOpen) return null;

  const setValue = (key, v) => setValues((prev) => ({ ...prev, [key]: v }));

  const handleSave = async () => {
    setSaving(true);
    setResult(null);
    const payload = {
      ...values,
      backup_interval_min: Number(values.backup_interval_min) || 30,
      daily_backup_time: values.daily_backup_time?.trim() || null,
      daily_restart_time: values.daily_restart_time?.trim() || null
    };
    try {
      const res = await fetch('/api/schedule', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setResult({ ok: true, message: t('schedSaved') });
      } else {
        setResult({ ok: false, message: data.detail || res.statusText });
      }
    } catch (e) {
      setResult({ ok: false, message: t('schedError') + ': ' + String(e) });
    } finally {
      setSaving(false);
    }
  };

  const row = (id, labelKey, control) => <div className="settings-field"><label htmlFor={id}>{t(labelKey)}</label>{control}</div>;
  const input = (id, key, props) => <input id={id} autoComplete="off" className="settings-input" value={values[key] ?? ''}
    onChange={(e) => setValue(key, e.target.value)} {...props} />;
  const toggle = (id, key) => <Switch id={id} on={values[key] === true} onChange={(on) => setValue(key, on)} />;

  return <Modal onClose={onClose} label={t('schedTitle')}>
    <DialogHeading title={t('schedTitle')} onClose={onClose} />
    <div className="dialog-body">
      <h3 className="form-section">{t('schedBackupsSection')}</h3>
      {row('sched-interval', 'schedInterval', input('sched-interval', 'backup_interval_min', { type: 'number', min: 5, max: 1440 }))}
      {row('sched-only-players', 'schedOnlyPlayers', toggle('sched-only-players', 'backup_only_with_players'))}
      {row('sched-daily-backup', 'schedDailyBackupTime', input('sched-daily-backup', 'daily_backup_time', { type: 'time' }))}
      <h3 className="form-section">{t('schedWatchdogSection')}</h3>
      {row('sched-auto-restart', 'schedAutoRestart', toggle('sched-auto-restart', 'auto_restart_on_crash'))}
      {row('sched-daily-restart', 'schedDailyRestartTime', input('sched-daily-restart', 'daily_restart_time', { type: 'time' }))}
      <p className="dialog-note">{t('schedAppliesNow')}</p>
      <Feedback result={result} className="dialog-note" />
    </div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
      <button type="button" className="button primary" onClick={handleSave} disabled={saving}>{t(saving ? 'saving' : 'save')}</button>
    </div>
  </Modal>;
}
