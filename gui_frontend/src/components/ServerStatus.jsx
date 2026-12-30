import { useI18n } from '../i18n.jsx';
import { formatDuration, serverState } from '../statusLogic.js';

const STATE_KEYS = { online: 'serverStatusOnline', offline: 'serverStatusOffline', starting: 'serverStatusStarting' };

// La latencia de la GUI queda como descripción emergente: es un dato de
// diagnóstico y no se anuncia con cada pulso.
export default function ServerStatus({ status, connectionState = 'connecting', latency = null }) {
  const { t } = useI18n();
  const state = serverState(status, connectionState);
  const key = STATE_KEYS[state] || (connectionState === 'connecting' ? 'guiConnecting' : 'guiReconnecting');
  return <div className={`status-badge ${state}`} data-connection={connectionState}
    title={state === 'online' && latency !== null ? t('latency', { ms: latency }) : undefined}>
    <h1><span className="status-dot" aria-hidden="true" /><span className="status-label" role="status">{t(key)}</span></h1>
    {state === 'online' && status.uptime > 0 && <p className="server-uptime">{t('uptimeSince', { time: formatDuration(status.uptime) })}</p>}
    {connectionState === 'reconnecting' && <p>{t('guiConnectionUnknown')}</p>}
  </div>;
}
