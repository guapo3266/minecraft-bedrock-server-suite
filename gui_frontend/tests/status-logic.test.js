import { describe, expect, it } from 'vitest';
import { STRINGS } from '../src/i18n.jsx';
import { PERMISSION_KEYS, mergePlayers } from '../src/playersLogic.js';
import { backupTriggerKey, describeMoment, formatDuration, formatMoment, serverState } from '../src/statusLogic.js';

describe('duraciones', () => {
  it.each([[0, '0 s'], [42, '42 s'], [60, '1 min'], [3599, '59 min'], [3723, '1 h 02 min'], [90000, '25 h 00 min'],
    [null, '0 s'], [undefined, '0 s'], [-5, '0 s']])('%s → %s', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text);
  });
});

describe('fechas locales del backend', () => {
  const now = new Date(2026, 11, 29, 0, 10);
  it('compara días de calendario, no periodos de 24 horas', () => {
    expect(describeMoment('2026-12-29 00:05', 'es', now)).toMatchObject({ day: 'today', time: '00:05' });
    expect(describeMoment('2026-12-28 23:59:59', 'es', now)).toMatchObject({ day: 'yesterday', time: '23:59' });
    expect(describeMoment('2026-12-27 23:59', 'es', now).day).toBe('other');
  });
  it('cruza el cambio de mes y de año', () => {
    const newYear = new Date(2027, 0, 1, 8, 0);
    expect(describeMoment('2026-12-31 22:00', 'es', newYear)).toMatchObject({ day: 'yesterday' });
    expect(describeMoment('2026-10-12 22:00', 'es', newYear).date).toContain('2026');
    expect(describeMoment('2026-10-12 22:00', 'es', now).date).not.toContain('2026');
  });
  it('una fecha que no se entiende no se inventa: se muestra el texto original', () => {
    const t = key => key;
    for (const text of ['ayer', '2026-02-31 10:00', '2026-12']) {
      expect(describeMoment(text, 'es', now)).toBeNull();
      expect(formatMoment(text, t, 'es', now)).toBe(text);
    }
    expect(formatMoment(null, t, 'es', now)).toBe('');
  });
});

describe('estado del servidor', () => {
  it('sin conexión con el panel no afirma encendido ni apagado', () => {
    for (const connection of ['connecting', 'reconnecting', undefined]) {
      expect(serverState({ running: true }, connection)).toBe('reconnecting');
      expect(serverState({ running: false }, connection)).toBe('reconnecting');
    }
  });
  it('distingue apagado, backup inicial y en línea', () => {
    expect(serverState({ running: false }, 'connected')).toBe('offline');
    expect(serverState({ running: true, initial_backup_in_progress: true }, 'connected')).toBe('starting');
    expect(serverState({ running: true }, 'connected')).toBe('online');
  });
});

describe('tipo de backup según el nombre', () => {
  it.each([['auto_backup_x_inicio_1.zip', 'backupTriggerInicio'], ['auto_backup_x_periodico_1.zip', 'backupTriggerPeriodico'],
    ['auto_backup_x_cierre_1.zip', 'backupTriggerCierre'], ['auto_backup_x_manual_1.zip', 'backupTriggerManual'],
    ['otro.zip', 'backupTriggerAuto']])('%s', (name, key) => {
    expect(backupTriggerKey(name)).toBe(key);
    expect(STRINGS.es[key]).toBeTruthy();
    expect(STRINGS.en[key]).toBeTruthy();
  });
});

describe('lista de jugadores', () => {
  const known = [{ name: 'Beto', permission: 'member', last_seen: '2026-12-29 18:44', online: true },
    { name: 'Alex', permission: 'operator', last_seen: '2026-12-29 10:00', online: false }];
  it('manda el estado en vivo: conectados primero, después los más recientes', () => {
    expect(mergePlayers(['Alex'], known).map(p => [p.name, p.online])).toEqual([['Alex', true], ['Beto', false]]);
    expect(mergePlayers([], known).map(p => p.name)).toEqual(['Beto', 'Alex']);
  });
  it('quien acaba de entrar aparece aunque aún no sea conocido, sin permiso inventado', () => {
    expect(mergePlayers(['Nuevo'], known)[0]).toEqual({ name: 'Nuevo', permission: null, allowlisted: null, last_seen: '', online: true });
  });
  it('no repite ni modifica la lista recibida', () => {
    const copy = structuredClone(known);
    expect(mergePlayers(['Alex', 'Beto'], known)).toHaveLength(2);
    expect(known).toEqual(copy);
    expect(mergePlayers()).toEqual([]);
  });
  it('todo permiso tiene texto en los dos idiomas', () => {
    for (const key of Object.values(PERMISSION_KEYS)) for (const lang of ['es', 'en']) expect(STRINGS[lang][key]).toBeTruthy();
  });
});
