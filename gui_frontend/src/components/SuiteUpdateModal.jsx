import { useState } from 'react';
import Modal from './Modal';
import { ConfirmDialog, DialogHeading } from './DialogParts';
import { useI18n } from '../i18n.jsx';
import { version } from '../../../version.json';
import { PHASE_KEYS } from '../suiteUpdateLogic';

export default function SuiteUpdateModal({ update, running, playerCount }) {
  const { t } = useI18n();
  const [confirming, setConfirming] = useState(false);
  const { info, checking, error, progress, inFlight } = update;
  const phase = progress?.phase || 'idle';
  const failed = ['error', 'rollback_failed', 'restart_failed'].includes(phase);
  const close = () => update.setOpen(false);
  return <Modal onClose={close} label={t('suiteUpdateTitle')}>
    <DialogHeading title={t('suiteUpdateTitle')} onClose={close} />
    <div className="dialog-body">
      <p className="muted">{t('suiteUpdateSeparate')}</p>
      <dl className="version-list"><div><dt>{t('suiteCurrentVersion')}</dt><dd>{version}</dd></div>
        <div><dt>{t('suiteLatestVersion')}</dt><dd>{info?.latest_version || '—'}</dd></div></dl>
      <div className="dialog-note">
        {info?.state === 'no_release' && <p>{t('suiteNoRelease')}</p>}
        {info?.state === 'unavailable' && <p className="warning-text">{t('suiteCheckUnavailable')}</p>}
        {info?.state === 'available' && !info.has_update && <p>{t('suiteUpToDate')}</p>}
        {info?.has_update && <p>{t('suiteNewVersion', { version: info.latest_version })}</p>}
        {info?.install_block && <p className="warning-text">{t(info.install_block === 'git_checkout' ? 'suiteGitCheckout' : 'suiteLauncherRequired')}</p>}
        {phase !== 'idle' && <p className={failed ? 'warning-text' : ''} role="status">{t(PHASE_KEYS[phase] || 'suitePhaseReconnecting')}</p>}
        {(error || progress?.detail) && <p className="break" role="alert">{error || progress.detail}</p>}
        {info?.release_url && <a className="text-link" href={info.release_url} target="_blank" rel="noopener noreferrer">{t('suiteReleaseNotes')}</a>}
      </div>
    </div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={() => update.check(true)} disabled={checking || inFlight}>{checking ? t('loading') : t('suiteCheckNow')}</button>
      {info?.url && info.install_block && <a className="button" href={info.url}>{t('suiteDownloadZip')}</a>}
      {info?.has_update && <button type="button" className="button primary" disabled={inFlight || !!info.install_block || checking} onClick={() => setConfirming(true)}>{t('suiteInstall')}</button>}
    </div>
    {confirming && <ConfirmDialog title={t('suiteConfirmTitle')} confirmLabel={t('suiteConfirmInstall')} danger={false}
      onClose={() => setConfirming(false)} onConfirm={() => { setConfirming(false); update.install(); }}>
      <p>{running ? t('suiteConfirmRunning', { count: playerCount || 0 }) : t('suiteConfirmStopped')}</p>
      <p className="muted">{t('suitePreserve')}</p>
    </ConfirmDialog>}
  </Modal>;
}
