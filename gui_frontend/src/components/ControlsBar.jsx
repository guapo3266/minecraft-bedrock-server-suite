import { useState } from 'react';
import { AnimatePresence } from 'framer-motion';
import ConfirmButton from './ConfirmButton';
import { ConfirmDialog } from './DialogParts';
import { useI18n } from '../i18n.jsx';

// Solo las acciones posibles, y una sola destacada: Iniciar con el servidor
// apagado y Crear backup con el servidor encendido.
export default function ControlsBar({ status, onAction }) {
  const { t } = useI18n();
  const running = Boolean(status.running);
  const updatingSuite = Boolean(status.suite_update_in_progress);
  const [confirming, setConfirming] = useState(null);
  const backup = <ConfirmButton key="backup" onClick={() => onAction('backup')} className={running ? 'primary' : ''}
    disabled={Boolean(status.backup_in_progress) || updatingSuite}>{t('backup')}</ConfirmButton>;

  return <div className="controls-actions" role="group" aria-label={t('serverControls')}>
    {running ? <>
      <button type="button" className="button" onClick={() => setConfirming('stop')} disabled={updatingSuite}>{t('stop')}</button>
      <button type="button" className="button" onClick={() => setConfirming('restart')} disabled={updatingSuite}>{t('restart')}</button>
      {backup}
    </> : <>
      {backup}
      <ConfirmButton key="start" onClick={() => onAction('start')} className="primary" disabled={updatingSuite}>{t('start')}</ConfirmButton>
    </>}
    <AnimatePresence>
      {confirming && <ConfirmDialog title={t(confirming === 'stop' ? 'confirmStopTitle' : 'confirmRestartTitle')}
        confirmLabel={t(confirming)} onClose={() => setConfirming(null)}
        onConfirm={() => { onAction(confirming); setConfirming(null); }}>
        <p>{t(confirming === 'stop' ? 'confirmStopMsg' : 'confirmRestartMsg')}</p>
      </ConfirmDialog>}
    </AnimatePresence>
  </div>;
}
