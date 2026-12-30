import { useState } from 'react';
import Modal from './Modal';
import { DialogHeading, Feedback } from './DialogParts';
import { useI18n } from '../i18n.jsx';
import { backupLocationErrorKey, previewBackupDir } from '../backupLocationLogic.js';

// Cambia la carpeta raíz de los backups (POST /api/backups/location). Los
// backups existentes no se mueven: el resultado dice cuántos quedan atrás.
export default function BackupLocationModal({ location, onClose, onSaved }) {
  const { t } = useI18n();
  const [value, setValue] = useState(location.custom ? location.root : '');
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null); // { ok, message, note }

  const preview = previewBackupDir(value, location);

  const handleSave = async () => {
    setSaving(true);
    setResult(null);
    try {
      const res = await fetch('/api/backups/location', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ root: value.trim() || null })
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        let note = '';
        if (data.left_behind === 1) {
          note = t('backupDirLeftBehindOne', { dir: data.previous_backup_dir });
        } else if (data.left_behind > 1) {
          note = t('backupDirLeftBehind', { count: data.left_behind, dir: data.previous_backup_dir });
        }
        setResult({ ok: true, message: t('backupDirSaved', { dir: data.location.backup_dir }), note });
        setValue(data.location.custom ? data.location.root : '');
        onSaved(data.location);
      } else {
        const key = backupLocationErrorKey(data.detail);
        setResult({ ok: false, message: key ? t(key) : (data.detail || res.statusText) });
      }
    } catch (e) {
      setResult({ ok: false, message: String(e) });
    } finally {
      setSaving(false);
    }
  };

  return <Modal onClose={onClose} label={t('backupDirTitle')}>
    <DialogHeading title={t('backupDirTitle')} onClose={onClose} />
    <div className="dialog-body">
      <p className="muted">{t('backupDirCurrent')}</p>
      <p className="mono break">{location.backup_dir}</p>
      <div className="field dialog-note">
        <label htmlFor="backup-dir-root">{t('backupDirRootLabel')}</label>
        <input id="backup-dir-root" type="text" autoComplete="off" spellCheck={false} value={value} placeholder={t('backupDirPlaceholder')}
          onChange={(e) => setValue(e.target.value)} className="settings-input mono" />
        <small>{t('backupDirPreview')} <span className="mono break">{preview}</span></small>
      </div>
      <p className="muted">{t('backupDirHelp')}</p>
      <Feedback result={result} className="dialog-note" />
    </div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={() => setValue('')} disabled={saving || !value}>{t('backupDirUseDefault')}</button>
      <button type="button" className="button" onClick={onClose}>{t('close')}</button>
      <button type="button" className="button primary" onClick={handleSave} disabled={saving}>{t(saving ? 'saving' : 'save')}</button>
    </div>
  </Modal>;
}
