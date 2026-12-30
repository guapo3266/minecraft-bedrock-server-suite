import { useState } from 'react';
import Modal from './Modal';
import { ConfirmDialog, DialogHeading } from './DialogParts';
import { useI18n } from '../i18n.jsx';

export default function UpdateModal({ isOpen, onClose, updateInfo, onConfirmUpdate, onRollback, isUpdating }) {
  const { t } = useI18n();
  const [confirmRollback, setConfirmRollback] = useState(false);
  if (!isOpen) return null;
  // "Sin versión verificable": sin datos, con has_update null/undefined o con
  // el backend marcando unavailable (comparación explícita, eqeqeq estricto).
  const versionUnavailable = !updateInfo || updateInfo.has_update === null || updateInfo.has_update === undefined || !!updateInfo.unavailable;
  const previous = updateInfo?.previous_version ? `v${updateInfo.previous_version}` : t('rollbackUnknown');

  return <Modal onClose={onClose} label={t('updaterTitle')}>
    <DialogHeading title={t('updaterTitle')} onClose={onClose} />
    <div className="dialog-body">
      {versionUnavailable ? <>
        <p><strong>{t('versionUnavailable')}</strong></p>
        <p className="muted">{t('versionUnavailableMsg')}</p>
      </> : <dl className="version-list">
        <div><dt>{t('currentVersion')}</dt><dd>{updateInfo.current_version || '—'}</dd></div>
        <div><dt>{t(updateInfo.has_update ? 'newVersion' : 'upToDate')}</dt><dd>{updateInfo.has_update ? `v${updateInfo.latest_version}` : ''}</dd></div>
      </dl>}
      <div className="dialog-note"><ul><li>{t('protection1')}</li><li>{t('protection2')}</li></ul></div>
      {updateInfo?.has_previous && <div className="dialog-note rollback-row">
        <p>{t('rollbackTitle')}: {previous}</p>
        <button type="button" className="text-link" onClick={() => setConfirmRollback(true)} disabled={isUpdating}>{t('rollbackNow')}</button>
      </div>}
    </div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={onClose}>{t('close')}</button>
      {updateInfo?.has_update && <button type="button" className="button primary" onClick={onConfirmUpdate} disabled={isUpdating}>
        {t(isUpdating ? 'updating' : 'updateNow')}</button>}
    </div>
    {/* Revertir reemplaza el BDS actual (destructivo) */}
    {confirmRollback && <ConfirmDialog title={t('rollbackConfirmTitle')} confirmLabel={t('rollbackNow')} busy={isUpdating}
      onClose={() => setConfirmRollback(false)} onConfirm={() => { setConfirmRollback(false); onRollback(); }}>
      <p>{t('rollbackConfirmMsg')}</p><p className="muted">{previous}</p>
    </ConfirmDialog>}
  </Modal>;
}
