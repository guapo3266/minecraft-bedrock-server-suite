import { useState, useRef, useEffect, useCallback, lazy, Suspense } from 'react';
import { AnimatePresence } from 'framer-motion';
import ActionMenu from './ActionMenu';
import { ConfirmDialog, Feedback } from './DialogParts';
import { useI18n } from '../i18n.jsx';
import { backupTriggerKey, formatMoment } from '../statusLogic';

// Se abre poco: fuera del bundle principal, igual que AddonsPanel.
const BackupLocationModal = lazy(() => import('./BackupLocationModal'));

export default function BackupsPanel({ backups = [], onRefresh, isRunning = false }) {
  const { t, lang } = useI18n();
  const [restoreTarget, setRestoreTarget] = useState(null); // backup a restaurar (confirm)
  const [deleteTarget, setDeleteTarget] = useState(null); // backup a eliminar (confirm)
  const [alertOpen, setAlertOpen] = useState(false); // alerta "apaga el servidor"
  const [result, setResult] = useState(null); // { ok: bool, message: string } tras el intento
  const [verifyResult, setVerifyResult] = useState(null); // feedback transitorio de verificacion
  const [verifying, setVerifying] = useState(null); // filename en verificacion
  const [working, setWorking] = useState(false); // restauración o borrado en curso
  const verifyTimerRef = useRef(null);
  // Carpeta donde se guardan (GET /api/backups/location) y su diálogo.
  const [location, setLocation] = useState(null);
  const [locationOpen, setLocationOpen] = useState(false);

  const fetchLocation = useCallback(async () => {
    try {
      const res = await fetch('/api/backups/location');
      if (res.ok) setLocation(await res.json());
    } catch {
      // Sin la ruta el panel sigue siendo usable; se reintenta al refrescar.
    }
  }, []);

  useEffect(() => {
    fetchLocation();
  }, [fetchLocation]);

  const handleRefresh = () => {
    onRefresh();
    fetchLocation();
  };

  const handleLocationSaved = (next) => {
    setLocation(next);
    onRefresh();
  };

  const handleRestoreClick = (backup) => {
    if (isRunning) {
      setAlertOpen(true);
      return;
    }
    setResult(null);
    setRestoreTarget(backup);
  };

  const handleConfirmRestore = async () => {
    const backup = restoreTarget;
    if (!backup || working) return;
    setWorking(true);
    try {
      const res = await fetch('/api/restore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: backup.filename })
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setResult({ ok: true, message: t('restoreSuccess') });
        onRefresh();
      } else {
        const detail = data.detail || res.statusText;
        setResult({ ok: false, message: detail });
      }
    } catch (e) {
      setResult({ ok: false, message: String(e) });
    } finally {
      setWorking(false);
    }
  };

  const handleDeleteClick = (backup) => {
    setResult(null);
    setDeleteTarget(backup);
  };

  const handleConfirmDelete = async () => {
    const backup = deleteTarget;
    if (!backup || working) return;
    setWorking(true);
    try {
      const res = await fetch(`/api/backups/${encodeURIComponent(backup.filename)}/delete`, {
        method: 'POST'
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setResult({ ok: true, message: t('deleteSuccess') });
        onRefresh();
      } else {
        const detail = data.detail || res.statusText;
        setResult({ ok: false, message: detail });
      }
    } catch (e) {
      setResult({ ok: false, message: String(e) });
    } finally {
      setWorking(false);
    }
  };

  const handleVerify = async (backup) => {
    setVerifying(backup.filename);
    setVerifyResult(null);
    try {
      const res = await fetch(`/api/backups/${encodeURIComponent(backup.filename)}/verify`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.status === 'ok') {
        setVerifyResult({ ok: true, message: t('verifyOk') });
      } else {
        const detail = data.detail || data.entry || res.statusText;
        setVerifyResult({ ok: false, message: t('verifyCorrupt', { entry: detail }) });
      }
    } catch (e) {
      setVerifyResult({ ok: false, message: t('verifyError', { err: String(e) }) });
    } finally {
      setVerifying(null);
      if (verifyTimerRef.current) clearTimeout(verifyTimerRef.current);
      verifyTimerRef.current = setTimeout(() => setVerifyResult(null), 8000);
    }
  };

  const describe = (backup) => formatMoment(backup.date, t, lang) || backup.filename;
  const size = (backup) => backup.size_mb === null || backup.size_mb === undefined ? '—' : `${backup.size_mb}\u00a0MB`;
  // En pantallas anchas verificar y restaurar están en la fila; en el resto, en el menú.
  const actionsFor = (backup) => [
    { id: 'download', label: t('download'), href: `/api/backups/${encodeURIComponent(backup.filename)}/download` },
    { id: 'verify', label: t('verify'), className: 'narrow-only', disabled: verifying === backup.filename, onSelect: () => handleVerify(backup) },
    { id: 'restore', label: t('restore'), className: 'narrow-only', onSelect: () => handleRestoreClick(backup) },
    { id: 'delete', separator: true, danger: true, label: t('delete'), onSelect: () => handleDeleteClick(backup) }
  ];
  const summary = (backup) => <p className="muted break">{describe(backup)} · {size(backup)}<br />{backup.filename}</p>;

  return <>
    <div className="panel-bar" role="group" aria-label={t('backupDirTitle')}>
      {location && <>
        <p className="break">{t('backupDirCurrent')} {location.backup_dir}</p>
        <button type="button" className="text-link" onClick={() => setLocationOpen(true)}>{t('backupDirChange')}</button>
      </>}
      <button type="button" className="text-link" onClick={handleRefresh}>{t('refresh')}</button>
    </div>
    {location?.custom && !location.exists && <p className="panel-feedback warning-text">{t('backupDirMissing')}</p>}
    {location?.setting_error && <p className="panel-feedback warning-text">{t('backupDirSettingIgnored')}</p>}
    <Feedback result={verifyResult} className="panel-feedback" />
    <div className="panel-scroll">
      {backups.length === 0 ? <p className="empty-state">{t('noBackups')}</p> : <table className="data-table">
        <thead><tr>
          <th scope="col">{t('colWhen')}</th><th scope="col">{t('colKind')}</th><th scope="col">{t('colSize')}</th>
          <th scope="col"><span className="visually-hidden">{t('actions')}</span></th>
        </tr></thead>
        <tbody>{backups.map((backup) => <tr key={backup.filename}>
          <td title={backup.filename}>{describe(backup)}</td>
          <td>{t(backupTriggerKey(backup.filename))}</td>
          <td>{size(backup)}</td>
          <td><div className="row-actions">
            <button type="button" className="text-link wide-only" disabled={verifying === backup.filename} onClick={() => handleVerify(backup)}
              aria-label={`${t('verify')}: ${describe(backup)}`}>{t(verifying === backup.filename ? 'verifying' : 'verify')}</button>
            <button type="button" className="text-link wide-only" onClick={() => handleRestoreClick(backup)}
              aria-label={`${t('restore')}: ${describe(backup)}`}>{t('restore')}</button>
            <ActionMenu label={t('actions')} triggerLabel={t('actionsFor', { name: describe(backup) })} items={actionsFor(backup)}
              triggerProps={{ 'data-menu-trigger': true }}>{t('more')}</ActionMenu>
          </div></td>
        </tr>)}</tbody>
      </table>}
    </div>

    <AnimatePresence>
      {locationOpen && location && <Suspense key="location" fallback={null}>
        <BackupLocationModal location={location} onClose={() => setLocationOpen(false)} onSaved={handleLocationSaved} />
      </Suspense>}
      {alertOpen && <ConfirmDialog key="running" title={t('restoreServerOn')} onClose={() => setAlertOpen(false)}>
        <p>{t('restoreServerOnMsg')}</p>
      </ConfirmDialog>}
      {deleteTarget && <ConfirmDialog key="delete" title={t('deleteConfirm')} confirmLabel={t('delete')} busy={working} result={result}
        onClose={() => setDeleteTarget(null)} onConfirm={handleConfirmDelete}>
        <p>{t('deleteWarning')}</p>{summary(deleteTarget)}
      </ConfirmDialog>}
      {restoreTarget && <ConfirmDialog key="restore" title={t('restoreConfirm')} confirmLabel={t(working ? 'restoring' : 'restore')} busy={working}
        result={result} onClose={() => setRestoreTarget(null)} onConfirm={handleConfirmRestore}>
        <p>{t('restoreWarning')}</p>{summary(restoreTarget)}
      </ConfirmDialog>}
    </AnimatePresence>
  </>;
}
