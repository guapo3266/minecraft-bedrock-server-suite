import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { LanguageProvider, STRINGS } from '../src/i18n.jsx';
import ControlsBar from '../src/components/ControlsBar.jsx';
import HardwareMeter from '../src/components/HardwareMeter.jsx';
import StatusStrip from '../src/components/StatusStrip.jsx';

const render = element => renderToStaticMarkup(<LanguageProvider>{element}</LanguageProvider>);
const buttons = html => html.match(/<button\b[^>]*>[\s\S]*?<\/button>/g) || [];
const action = (html, text) => buttons(html).find(button => button.includes(text));
const hardware = {
  ram_mb: 428.5, cpu_pct: 7.2, total_ram_gb: 16, system_available_gb: 10.4,
  disk_free_gb: 210.2, disk_total_gb: 930, disk_used_pct: 77.4
};

const primaries = html => buttons(html).filter(button => /class="[^"]*\bprimary\b/.test(button));

describe('acciones: solo las posibles y una destacada', () => {
  it('apagado: Iniciar destaca y Crear backup sigue disponible', () => {
    const html = render(<ControlsBar status={{ running: false }} onAction={() => {}} />);
    expect(buttons(html)).toHaveLength(2);
    expect(primaries(html)).toEqual([action(html, STRINGS.es.start)]);
    expect(action(html, STRINGS.es.backup)).toBeTruthy();
    expect(html).not.toContain('disabled');
  });
  it('encendido: no ofrece Iniciar; Crear backup destaca', () => {
    const html = render(<ControlsBar status={{ running: true }} onAction={() => {}} />);
    expect(buttons(html)).toHaveLength(3);
    expect(action(html, `>${STRINGS.es.start}<`)).toBeUndefined();
    expect(primaries(html)).toEqual([action(html, STRINGS.es.backup)]);
    expect(action(html, STRINGS.es.stop)).toBeTruthy();
    expect(action(html, STRINGS.es.restart)).toBeTruthy();
    expect(html).not.toContain('disabled');
  });
  it('un backup en curso sigue bloqueando otro envío de backup', () => {
    const html = render(<ControlsBar status={{ running: true, backup_in_progress: true }} onAction={() => {}} />);
    expect(action(html, STRINGS.es.backup)).toContain('disabled');
    expect(action(html, STRINGS.es.stop)).not.toContain('disabled');
  });
});

describe('franja de estado: jugadores y último backup', () => {
  const backup = { filename: 'auto_backup_demo_manual_20200102_0304_ab12.zip', date: '2020-01-02 03:04:05', size_mb: 24.6 };
  const strip = props => render(<StatusStrip status={{ running: true, players: ['Alex', 'Steve'], player_count: 2 }}
    connectionState="connected" latency={5} backups={[backup]} onAction={() => {}} {...props} />);
  it('muestra quién juega y el último backup con su tipo y tamaño', () => {
    const html = strip();
    expect(html).toContain('2 jugadores');
    expect(html).toContain('Alex, Steve');
    expect(html).toContain('03:04');
    expect(html).toContain(`${STRINGS.es.backupTriggerManual} · 24.6`);
  });
  it('sin conexión con el panel no afirma quién está dentro ni un backup en curso', () => {
    const html = strip({ connectionState: 'reconnecting', status: { running: true, players: ['Alex'], player_count: 1, backup_in_progress: true } });
    expect(html).not.toContain('Alex');
    expect(html).not.toContain('status-players');
    expect(html).not.toContain(`>${STRINGS.es.serverStatusBackup}<`);
    expect(html).toContain('03:04');
  });
  it('el backup en curso solo se anuncia con datos confirmados', () => {
    expect(strip({ status: { running: true, backup_in_progress: true } })).toContain(`<h2>${STRINGS.es.serverStatusBackup}</h2>`);
  });
  it('sin backups ni jugadores lo dice, sin inventar datos', () => {
    const html = strip({ backups: [], status: { running: false } });
    expect(html).toContain(STRINGS.es.lastBackupNone);
    expect(html).toContain(STRINGS.es.playersInsideNone);
    expect(html).not.toContain('MB');
  });
});

describe('recursos compactos sin perder datos ni historial', () => {
  it('mantiene RAM, CPU, disco y versión', () => {
    const html = render(<HardwareMeter hardware={hardware} running version="1.21.100.6" />);
    for (const label of [STRINGS.es.ram, STRINGS.es.cpu, STRINGS.es.disk, STRINGS.es.bdsVersion]) expect(html).toContain(label);
    for (const number of ['428.5', '7.2', '210.2', '930', '10.4', '1.21.100.6']) expect(html).toContain(number);
  });
  it('conserva los rangos 1/6/24 h y el rango inicial seleccionado', () => {
    const html = render(<HardwareMeter hardware={hardware} running />);
    for (const hours of [1, 6, 24]) expect(html).toContain(`${hours}h`);
    expect(action(html, '24h')).toContain('aria-pressed="true"');
  });
  it('no representa CPU ni RAM en uso con el servidor apagado', () => {
    const html = render(<HardwareMeter hardware={hardware} running={false} />);
    const values = [...html.matchAll(/class="metric-value">([\s\S]*?)<\/strong>/g)]
      .map(match => match[1].replace(/<[^>]*>/g, ''));
    expect(values).toEqual([STRINGS.es.off, '0.0%', '210.2 GB libres']);
  });
  it('no oculta la advertencia de disco bajo al compactar', () => {
    const html = render(<HardwareMeter hardware={{ ...hardware, disk_free_gb: 1.2 }} running />);
    expect(html).toContain('metric-warning');
    expect(html).toContain(STRINGS.es.diskLow);
  });
  it('la versión conocida no repite cómo se detectó; la desconocida mantiene la ayuda', () => {
    const known = render(<HardwareMeter hardware={hardware} running version="1.21.100.6" />);
    const unknown = render(<HardwareMeter hardware={hardware} running />);
    expect(known).not.toContain(STRINGS.es.bdsVersionHint);
    expect(unknown).toContain(STRINGS.es.bdsVersionHint);
    expect(known).not.toMatch(/<p[^>]*><\/p>/);
  });
});
