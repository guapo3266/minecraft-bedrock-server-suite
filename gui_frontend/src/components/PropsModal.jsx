import { useState, useEffect } from 'react';
import Modal from './Modal';
import GlassSelect from './GlassSelect';
import { DialogHeading, Feedback, Switch } from './DialogParts';
import { useI18n } from '../i18n.jsx';
import { FIELDS } from '../propsFields';

export default function PropsModal({ isOpen, onClose, fields, serverRunning, onSaved = () => {} }) {
  const { t } = useI18n();
  const [values, setValues] = useState({});
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null); // { ok, message }

  useEffect(() => {
    if (isOpen) {
      setValues(fields || {});
      setResult(null);
    }
  }, [isOpen, fields]);

  if (!isOpen) return null;

  const setValue = (key, v) => setValues((prev) => ({ ...prev, [key]: v }));

  const handleSave = async () => {
    setSaving(true);
    setResult(null);
    try {
      const res = await fetch('/api/server_properties', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ values })
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setResult({ ok: true, message: t('propsSaved') });
        // El puerto de "Conexión" sale de server.properties (2026-10-21).
        onSaved();
      } else {
        setResult({ ok: false, message: data.detail || res.statusText });
      }
    } catch (e) {
      setResult({ ok: false, message: t('propsError') + ': ' + String(e) });
    } finally {
      setSaving(false);
    }
  };

  const control = (field) => {
    const id = `props-${field.key}`, value = values[field.key];
    if (field.type === 'bool') return <Switch id={id} on={value === 'true'} onChange={(on) => setValue(field.key, String(on))} />;
    if (field.type === 'select') return <GlassSelect id={id} label={t(field.label)} value={value || ''}
      onChange={(next) => setValue(field.key, next)} options={field.options.map(option => ({ id: option, label: option }))} />;
    return <input id={id} type={field.type === 'number' ? 'number' : 'text'} autoComplete="off" min={field.min} max={field.max}
      value={value || ''} onChange={(e) => setValue(field.key, e.target.value)} className="settings-input" />;
  };

  return <Modal onClose={onClose} label={t('propsTitle')}>
    <DialogHeading title={t('propsTitle')} onClose={onClose} />
    <div className="dialog-body">
      {FIELDS.map((field) => <div key={field.key} className="settings-field">
        <label htmlFor={`props-${field.key}`}>{t(field.label)}</label>{control(field)}
      </div>)}
      {serverRunning && <p className="dialog-note">{t('propsRestartNotice')}</p>}
      <Feedback result={result} className="dialog-note" />
    </div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
      <button type="button" className="button primary" onClick={handleSave} disabled={saving}>{t(saving ? 'saving' : 'save')}</button>
    </div>
  </Modal>;
}
