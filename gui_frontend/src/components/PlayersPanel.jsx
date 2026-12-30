import { useState, useEffect, useRef } from 'react';
import { AnimatePresence } from 'framer-motion';
import ActionMenu from './ActionMenu';
import { ConfirmDialog, Feedback } from './DialogParts';
import { useI18n } from '../i18n.jsx';
import { resultadoComando } from '../commandLogic';
import { PERMISSION_KEYS, mergePlayers } from '../playersLogic';
import { formatDuration, formatMoment } from '../statusLogic';

export default function PlayersPanel({ players = [], playersData = null, isRunning = false, onRefreshPlayers = () => {} }) {
  const { t, lang } = useI18n();
  const [result, setResult] = useState(null);
  const [busyPlayer, setBusyPlayer] = useState(null); // jugador con un comando en curso
  const [banTarget, setBanTarget] = useState(null); // jugador a banear (confirm)
  const [sessionTotals, setSessionTotals] = useState({}); // name -> segundos jugados (7d)
  const timerRef = useRef(null);

  // Tiempo de juego de los ultimos 7 dias (historial SQLite; refresca con la
  // vista de jugadores, que ya se recarga tras cada accion)
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch('/api/history/sessions?days=7');
        const data = await res.json();
        if (!cancelled) {
          const map = {};
          (data.totals || []).forEach((x) => { map[x.player] = x.total_sec; });
          setSessionTotals(map);
        }
      } catch {
        /* historial opcional */
      }
    })();
    return () => { cancelled = true; };
  }, [playersData]);

  useEffect(() => {
    if (result) {
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => setResult(null), 6000);
    }
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [result]);

  // Un 4xx/5xx vuelve como {status: 'error'}: no se anuncia como enviado.
  const sendCommand = async (command) => {
    const res = await fetch('/api/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command })
    });
    const data = await res.json().catch(() => ({}));
    return resultadoComando(res.ok, res.status, data);
  };

  // BDS aplica op/deop/allowlist escribiendo sus archivos al procesar el
  // comando (asincrono al stdin): doble refresco para capturar el resultado.
  const refreshSoon = () => {
    onRefreshPlayers();
    setTimeout(onRefreshPlayers, 1500);
  };

  const runAction = async (player, command) => {
    setBusyPlayer(player);
    setResult(null);
    try {
      const data = await sendCommand(`${command} "${player}"`);
      if (data.status === 'ok') {
        setResult({ ok: true, message: t('playerActionSent', { action: command, player }) });
        refreshSoon();
      } else if (data.status === 'offline') {
        setResult({ ok: false, message: t('serverOff') });
      } else {
        // stdin del wrapper roto o rechazo HTTP: es un fallo, nunca "enviado".
        setResult({ ok: false, message: t('playerActionFailed', { err: data.message || data.status }) });
      }
    } catch (e) {
      setResult({ ok: false, message: t('playerActionFailed', { err: String(e) }) });
    } finally {
      setBusyPlayer(null);
    }
  };

  // "Ban" en BDS = fuera de la allowlist + kick (con allow-list=true no puede volver)
  const runBan = async (player) => {
    setBusyPlayer(player);
    setResult(null);
    try {
      const data = await sendCommand(`allowlist remove "${player}"`);
      if (data.status === 'offline') {
        setResult({ ok: false, message: t('serverOff') });
        return;
      }
      if (data.status !== 'ok') {
        setResult({ ok: false, message: t('playerActionFailed', { err: data.message || data.status }) });
        return;
      }
      const kickData = await sendCommand(`kick "${player}"`);
      if (kickData.status !== 'ok') {
        setResult({ ok: false, message: t('playerActionFailed', { err: kickData.message || kickData.status }) });
        return;
      }
      setResult({ ok: true, message: t('playerBanned', { player }) });
      refreshSoon();
    } catch (e) {
      setResult({ ok: false, message: t('playerActionFailed', { err: String(e) }) });
    } finally {
      setBusyPlayer(null);
    }
  };

  const rows = mergePlayers(players, playersData?.known);
  const command = (player, id, labelKey, text) => ({ id, label: t(labelKey), onSelect: () => runAction(player.name, text) });
  const actionsFor = (player) => [
    ...(player.online ? [command(player, 'kick', 'kick', 'kick')] : []),
    // Sin ficha todavía (acaba de entrar) no se sabe qué permiso tiene.
    ...(player.permission === null ? [] : [
      player.permission === 'operator' ? command(player, 'deop', 'playersDeop', 'deop') : command(player, 'op', 'makeOperator', 'op'),
      player.allowlisted ? command(player, 'al-remove', 'playersAllowRemove', 'allowlist remove')
        : command(player, 'al-add', 'playersAllowAdd', 'allowlist add'),
      { id: 'ban', separator: true, danger: true, label: t('ban'), onSelect: () => setBanTarget(player.name) }
    ])
  ];

  return <>
    {playersData?.allow_list_enabled === false && <div className="panel-bar"><p>{t('playersAllowListOff')}</p></div>}
    <Feedback result={result} className="panel-feedback" />
    <div className="panel-scroll">
      {rows.length === 0 ? <p className="empty-state">{t('playersNoKnown')}</p> : <table className="data-table">
        <thead><tr>
          <th scope="col">{t('colName')}</th><th scope="col">{t('colPermission')}</th>
          <th scope="col" className="wide-only">{t('colLastSeen')}</th><th scope="col" className="wide-only">{t('colPlayed')}</th>
          <th scope="col">{t('colState')}</th>{isRunning && <th scope="col"><span className="visually-hidden">{t('actions')}</span></th>}
        </tr></thead>
        <tbody>{rows.map((player) => <tr key={player.name}>
          <td>{player.name}</td>
          <td>{player.permission ? t(PERMISSION_KEYS[player.permission] || 'permDefault') : '—'}</td>
          <td className="wide-only">{formatMoment(player.last_seen, t, lang) || '—'}</td>
          <td className="wide-only">{sessionTotals[player.name] >= 60 ? formatDuration(sessionTotals[player.name]) : '—'}</td>
          <td className={player.online ? 'present' : ''}>{t(player.online ? 'playerInside' : 'playerOutside')}</td>
          {isRunning && <td><div className="row-actions">
            <ActionMenu label={t('actions')} triggerLabel={t('actionsFor', { name: player.name })} items={actionsFor(player)}
              triggerProps={{ disabled: busyPlayer === player.name }}>{t('actions')}</ActionMenu>
          </div></td>}
        </tr>)}</tbody>
      </table>}
    </div>

    {/* Confirmación de ban: allowlist remove + kick (destructivo) */}
    <AnimatePresence>
      {banTarget && <ConfirmDialog title={t('banConfirmTitle', { player: banTarget })} confirmLabel={t('ban')}
        onClose={() => setBanTarget(null)} onConfirm={() => { setBanTarget(null); runBan(banTarget); }}>
        <p>{t('banConfirmMsg')}</p>
      </ConfirmDialog>}
    </AnimatePresence>
  </>;
}
