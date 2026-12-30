// Une los jugadores conectados (estado en vivo) con los conocidos (historial):
// quien acaba de entrar aparece aunque la lista de conocidos aún no lo traiga.
// Conectados primero; después, los vistos más recientemente.
export function mergePlayers(online = [], known = []) {
  const inside = new Set(online);
  const names = new Set(known.map(player => player.name));
  const missing = online.filter(name => !names.has(name))
    .map(name => ({ name, permission: null, allowlisted: null, last_seen: '' }));
  return [...missing, ...known]
    .map(player => ({ ...player, online: inside.has(player.name) }))
    .sort((a, b) => Number(b.online) - Number(a.online) || (b.last_seen || '').localeCompare(a.last_seen || ''));
}

export const PERMISSION_KEYS = { operator: 'permOperator', member: 'permMember', visitor: 'permVisitor', default: 'permDefault' };
