import { useState, useRef, useEffect, useMemo } from 'react';
import { EllipsisVertical } from 'lucide-react';
import { useI18n } from '../i18n.jsx';
import ActionMenu from './ActionMenu';

const TYPE_FILTERS = [
  { id: 'all', labelKey: 'filterAll', match: () => true },
  { id: 'error', labelKey: 'filterError', match: (l) => l.type === 'error' },
  { id: 'players', labelKey: 'filterPlayers', match: (l) => l.type === 'join' || l.type === 'leave' },
  { id: 'system', labelKey: 'filterSystem', match: (l) => l.type === 'system' || l.type === 'backup' },
  { id: 'command', labelKey: 'filterCommand', match: (l) => l.type === 'command' }
];

const QUICK_COMMANDS = [
  { command: 'time set day', labelKey: 'cmdDay' },
  { command: 'time set night', labelKey: 'cmdNight' },
  { command: 'weather clear', labelKey: 'cmdWeatherClear' },
  { command: 'list', labelKey: 'cmdList' },
  { command: 'backup', labelKey: 'cmdBackup' },
  { command: 'gamerule keepinventory true', labelKey: 'cmdKeepInventory' },
  { command: 'gamerule showcoordinates true', labelKey: 'cmdShowCoords' }
];

// Solo estos tipos cambian el color de la línea; el resto se lee normal. Los
// mensajes del wrapper llegan como 'info' y se atenúan igual que los de sistema.
const TINTED_TYPES = ['system', 'backup', 'command', 'error'];
function lineClass({ type, text }) {
  if (TINTED_TYPES.includes(type)) return `log-line log-${type}`;
  return (text || '').startsWith('[Wrapper]') ? 'log-line log-system' : 'log-line';
}

const HISTORY_MAX = 50;

// Prefijo crudo de log de BDS ("[2026-08-16 02:43:56:435 INFO]"): la hora ya
// se muestra en log.time, asi que se elimina al render para no duplicar
// timestamps por linea. Solo limpia la presentacion: el filtro de busqueda
// y el backend siguen trabajando sobre el texto original.
const RAW_LOG_PREFIX_RE = /^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}:\d{3} (?:INFO|WARN|WARNING|ERROR|DEBUG|TRACE)\]\s?/;

function cleanLogText(text) {
  return (text || '').replace(RAW_LOG_PREFIX_RE, '');
}

export default function TerminalConsole({ logs, onSendCommand, onClearLogs, isRunning, expanded = false, onToggleExpand }) {
  const [input, setInput] = useState('');
  const [filter, setFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
  const [autoScroll, setAutoScroll] = useState(true);
  const [history, setHistory] = useState([]);
  const [historyIdx, setHistoryIdx] = useState(-1);
  const bodyRef = useRef(null), contentRef = useRef(null), lastTopRef = useRef(0);
  const expandRef = useRef(null);
  const { t } = useI18n();

  useEffect(() => {
    if (!expanded) return;
    const onKey = event => {
      // Escape cierra primero el menú o diálogo que esté por encima.
      if (event.key !== 'Escape' || event.defaultPrevented || document.querySelector('[role="dialog"], [role="menu"]')) return;
      event.preventDefault();
      onToggleExpand();
      expandRef.current?.focus({ preventScroll: true });
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [expanded, onToggleExpand]);

  const filteredLogs = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const active = TYPE_FILTERS.find((f) => f.id === typeFilter) || TYPE_FILTERS[0];
    return logs.filter((l) => {
      if (!active.match(l)) return false;
      if (q && !(l.text || '').toLowerCase().includes(q)) return false;
      return true;
    });
  }, [logs, filter, typeFilter]);

  useEffect(() => {
    const el = bodyRef.current;
    if (!el || !autoScroll) return;
    const follow = () => { el.scrollTop = el.scrollHeight; };
    follow();
    // Las líneas también crecen sin que lleguen logs: al cargar la fuente o al
    // cambiar el ancho de la ventana.
    const observer = new ResizeObserver(follow);
    observer.observe(el);
    observer.observe(contentRef.current);
    return () => observer.disconnect();
  }, [filteredLogs, autoScroll, expanded]);

  const handleScroll = () => {
    const el = bodyRef.current;
    if (!el) return;
    // Solo subir pausa la lectura; que el contenido crezca, no.
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 24) setAutoScroll(true);
    else if (el.scrollTop < lastTopRef.current) setAutoScroll(false);
    lastTopRef.current = el.scrollTop;
  };

  const jumpToLatest = () => {
    setAutoScroll(true);
    const el = bodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const cmd = input.trim();
    if (!cmd) return;
    onSendCommand(cmd);
    setHistory((prev) => [...prev.filter((c) => c !== cmd), cmd].slice(-HISTORY_MAX));
    setHistoryIdx(-1);
    setInput('');
  };

  const handleKeyDown = (e) => {
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (history.length === 0) return;
      const idx = historyIdx < 0 ? history.length - 1 : Math.max(0, historyIdx - 1);
      setHistoryIdx(idx);
      setInput(history[idx]);
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (historyIdx < 0) return;
      const idx = historyIdx + 1;
      if (idx >= history.length) {
        setHistoryIdx(-1);
        setInput('');
      } else {
        setHistoryIdx(idx);
        setInput(history[idx]);
      }
    }
  };

  return <section className="terminal-panel" aria-label={t('liveConsole')}>
    <div className="terminal-toolbar">
      <div className="console-filters" role="group" aria-label={t('consoleFilters')}>
        {TYPE_FILTERS.map(({ id, labelKey }) => <button type="button" key={id} className="filter-button"
          aria-pressed={typeFilter === id} onClick={() => setTypeFilter(id)}>{t(labelKey)}</button>)}
      </div>
      <div className="console-tools">
        <input type="search" className="console-search" value={filter} onChange={(e) => setFilter(e.target.value)}
          placeholder={t('searchShort')} aria-label={t('searchPlaceholder')} autoComplete="off" />
        <button ref={expandRef} type="button" className="button quiet" aria-pressed={expanded} onClick={onToggleExpand}>
          {t(expanded ? 'collapseConsole' : 'expandConsole')}</button>
        <button type="button" className="button quiet" onClick={onClearLogs}>{t('clear')}</button>
      </div>
    </div>

    <div ref={bodyRef} onScroll={handleScroll} className="terminal-log" role="log" aria-live="polite" tabIndex={0} aria-label={t('liveConsole')}><div ref={contentRef}>
      {filteredLogs.length === 0 ? <p className="log-empty">{t(logs.length === 0 ? 'waitingLogs' : 'searchNoMatch')}</p>
        : filteredLogs.map((log) => log.type === 'session_start'
          ? <div key={log.id} role="separator" aria-label={t('prevSession')} className="log-separator">{t('prevSession')}</div>
          : <div key={log.id} className={lineClass(log)}>
            <time>{log.time}</time><span>{cleanLogText(log.text)}</span>
          </div>)}
    </div></div>

    {/* Con la lectura en pausa las líneas nuevas no mueven la vista. */}
    {!autoScroll && <button type="button" className="jump-latest" onClick={jumpToLatest}>{t('jumpToLatest')}</button>}

    <form onSubmit={handleSubmit} className="console-form">
      <input type="text" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={handleKeyDown} autoComplete="off" spellCheck={false}
        placeholder={t(isRunning ? 'placeholderRunning' : 'placeholderStopped')} aria-label={t('commandLabel')} />
      <ActionMenu label={t('quickCommands')} className="quiet" width={236}
        items={QUICK_COMMANDS.map(({ command, labelKey }) => ({ id: command, label: t(labelKey), onSelect: () => onSendCommand(command) }))}>
        <span className="wide-only">{t('quickCommands')}</span><EllipsisVertical className="narrow-only" size={18} aria-hidden="true" />
      </ActionMenu>
      <button type="submit" className="button">{t('send')}</button>
    </form>
  </section>;
}
