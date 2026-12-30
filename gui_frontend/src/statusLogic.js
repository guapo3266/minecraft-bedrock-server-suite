// Lógica de la franja de estado y de las fechas de las tablas, sin React
// (tests/status-logic.test.js).

// 3723 → "1 h 02 min"; por debajo de un minuto, segundos.
export function formatDuration(totalSeconds) {
  const seconds = Math.max(0, Math.floor(totalSeconds || 0));
  const hours = Math.floor(seconds / 3600), minutes = Math.floor((seconds % 3600) / 60);
  if (hours > 0) return `${hours} h ${String(minutes).padStart(2, '0')} min`;
  return minutes > 0 ? `${minutes} min` : `${seconds} s`;
}

// El backend escribe fechas locales "YYYY-MM-DD HH:MM[:SS]". Se leen por
// partes: Date.parse trataría algunas variantes como UTC.
function parseLocal(text) {
  const parts = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(text || '');
  if (!parts) return null;
  const [year, month, day, hour, minute] = parts.slice(1).map(Number);
  const date = new Date(year, month - 1, day, hour, minute);
  return date.getMonth() === month - 1 && date.getDate() === day ? date : null;
}

// { day: 'today' | 'yesterday' | 'other', time: '18:30', date: '12 oct' } o
// null si la fecha no se entiende (quien llama muestra el texto original).
export function describeMoment(text, lang = 'es', now = new Date()) {
  const date = parseLocal(text);
  if (!date) return null;
  const midnight = value => new Date(value.getFullYear(), value.getMonth(), value.getDate());
  const days = Math.round((midnight(now) - midnight(date)) / 86400000);
  return {
    day: days === 0 ? 'today' : days === 1 ? 'yesterday' : 'other',
    time: text.slice(11, 16),
    date: new Intl.DateTimeFormat(lang, {
      day: 'numeric', month: 'short', ...(date.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' })
    }).format(date)
  };
}

const MOMENT_KEYS = { today: 'momentToday', yesterday: 'momentYesterday', other: 'momentOther' };

// "Hoy, 18:30" · "Ayer, 18:30" · "12 oct, 18:30".
export function formatMoment(text, t, lang, now) {
  const moment = describeMoment(text, lang, now);
  return moment ? t(MOMENT_KEYS[moment.day], moment) : text || '';
}

// Etiqueta del disparador SOLO para mostrar (la rotación usa mtime, no parsea
// nombres): si el nombre no coincide con ninguno conocido, cae en "Backup".
const TRIGGERS = [['_inicio_', 'backupTriggerInicio'], ['_periodico_', 'backupTriggerPeriodico'],
  ['_cierre_', 'backupTriggerCierre'], ['_manual_', 'backupTriggerManual']];
export function backupTriggerKey(filename) {
  return TRIGGERS.find(([mark]) => filename.includes(mark))?.[1] || 'backupTriggerAuto';
}

// Sin un estado reciente recibido por WS, no presentar el último dato como
// estado en vivo. Desconectar la GUI NO equivale a detener el proceso BDS.
export function serverState(status, connectionState) {
  if (connectionState !== 'connected') return 'reconnecting';
  if (!status.running) return 'offline';
  // El wrapper hace su backup inicial antes de lanzar BDS: aún no se puede entrar.
  return status.initial_backup_in_progress ? 'starting' : 'online';
}
