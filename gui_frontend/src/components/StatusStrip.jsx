import { useI18n } from '../i18n.jsx';
import { backupTriggerKey, describeMoment } from '../statusLogic.js';
import ControlsBar from './ControlsBar';
import ServerStatus from './ServerStatus';

const BACKUP_KEYS = { today: 'lastBackupToday', yesterday: 'lastBackupYesterday', other: 'lastBackupOther' };

// Lo importante, a la vista en todas las secciones: si está en línea, quién
// juega y cuándo fue el último backup. `compact` reduce la franja en pantallas
// estrechas fuera de Servidor, donde lo que se busca es la lista.
export default function StatusStrip({ status, connectionState, latency, backups, onAction, compact = false }) {
  const { t, lang } = useI18n();
  const connected = connectionState === 'connected';
  const players = status.players || [];
  const count = status.player_count ?? players.length;
  const latest = backups[0];
  const moment = latest && describeMoment(latest.date, lang);
  const names = players.join(', ');
  const trigger = latest && backupTriggerKey(latest.filename);
  // Sin estado reciente no se afirma quién está dentro ni que haya un backup en curso.
  const inProgress = connected && Boolean(status.backup_in_progress);

  return <section className={`status-strip ${compact ? 'compact' : ''}`} aria-label={t('serverStatusLabel')}>
    <ServerStatus status={status} connectionState={connectionState} latency={latency} />
    {connected && <div className="status-players">
      <h2>{count > 1 ? t('playersInside', { count }) : t(count === 1 ? 'playersInsideOne' : 'playersInsideNone')}</h2>
      {names && <p title={names}>{names}</p>}
    </div>}
    <div className="status-backup">
      <h2>{inProgress ? t('serverStatusBackup') : moment ? t(BACKUP_KEYS[moment.day], moment) : t('lastBackupNone')}</h2>
      {!inProgress && moment && <p>{trigger !== 'backupTriggerAuto' && `${t(trigger)} · `}{latest.size_mb}{'\u00a0'}MB</p>}
    </div>
    <ControlsBar status={status} onAction={onAction} />
  </section>;
}
