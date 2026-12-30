import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LanguageProvider, STRINGS } from '../src/i18n.jsx';
import { DEFAULTS } from '../src/appearance/settings';
import Appearance from '../src/components/Appearance';
import ConnectivityCard from '../src/components/ConnectivityCard';
import PropsModal from '../src/components/PropsModal';
import ScheduleModal from '../src/components/ScheduleModal';
import BackupLocationModal from '../src/components/BackupLocationModal';
import SuiteUpdateModal from '../src/components/SuiteUpdateModal';
import UpdateModal from '../src/components/UpdateModal';

vi.mock('../src/components/Modal', () => ({ default: ({ children }) => <section>{children}</section> }));
afterEach(() => vi.unstubAllGlobals());

const render = element => renderToStaticMarkup(<LanguageProvider>{element}</LanguageProvider>);
const appearance = overrides => ({
  settings: DEFAULTS, effectiveEffects: 'full', reducedMotion: false,
  url: 'blob:foto', update: () => {}, chooseImage: () => {}, reset: () => {}, ...overrides
});
const close = () => {};

for (const lang of ['es', 'en']) {
  describe(`textos esenciales de la GUI (${lang})`, () => {
    const text = STRINGS[lang];
    const inLanguage = element => {
      vi.stubGlobal('localStorage', { getItem: () => lang });
      return render(element);
    };

    it('Apariencia conserva etiquetas y límites sin anunciar estados normales', () => {
      for (const overrides of [{}, { effectiveEffects: 'reduced' }]) {
        const html = inLanguage(<Appearance open onClose={close} appearance={appearance(overrides)} glassStatus="ready" />);
        expect(html).not.toContain('eyebrow');
        expect(html).not.toContain('role="status"');
        for (const key of ['appearanceTheme', 'appearanceEffects', 'appearanceImageHint', 'appearanceTransparency', 'appearanceTransparencyProtected']) {
          expect(html).toContain(text[key]);
        }
        expect(html).toContain('aria-describedby="background-file-hint"');
        expect(html).toContain('aria-describedby="appearance-transparency-hint"');
      }
    });

    it('Apariencia sigue avisando del fallback y de la preferencia del sistema', () => {
      const fallback = inLanguage(<Appearance open onClose={close} appearance={appearance()} glassStatus="fallback" />);
      const reduced = inLanguage(<Appearance open onClose={close} appearance={appearance({ reducedMotion: true, effectiveEffects: 'reduced' })} glassStatus="reduced" />);
      expect(fallback).toContain(text.appearanceGlassFallback);
      expect(reduced).toContain(text.appearanceSystemReduced);
      expect(fallback).toContain('role="status"');
      expect(reduced).toContain('role="status"');
    });

    it('sin foto solo ofrece lo que tiene efecto: imagen, tema y efectos', () => {
      const html = inLanguage(<Appearance open onClose={close} appearance={appearance({ url: null })} glassStatus="reduced" />);
      for (const key of ['appearanceImageHint', 'appearanceTheme', 'appearanceEffects']) expect(html).toContain(text[key]);
      expect(html).not.toContain(text.appearanceTransparency);
      expect(html).not.toContain('type="range"');
    });

    it('sin lectura protegida no deja descripciones vacías o referencias colgantes', () => {
      const html = inLanguage(<Appearance open onClose={close} appearance={appearance({ settings: { ...DEFAULTS, readability: false } })} glassStatus="ready" />);
      expect(html).not.toContain('appearance-transparency-hint');
      expect(html).not.toContain(text.appearanceTransparencyProtected);
    });

    it('Conexión conserva direcciones, copiar y requisito UDP sin duplicar el estado', () => {
      const html = inLanguage(<ConnectivityCard running connectivity={{ lan_ip: '192.168.1.20', public_ip: '198.51.100.44', port: '19133' }} onRefresh={close} />);
      expect(html).toContain('192.168.1.20:19133');
      expect(html).toContain('198.51.100.44:19133');
      expect(html).toContain(text.inviteOutside.replace('{port}', '19133'));
      expect(html).toContain(text.copy);
      expect(html).not.toContain('animate-pulse');
    });

    it('Configuración y Programación conservan cuándo se aplican los cambios', () => {
      const props = inLanguage(<PropsModal isOpen onClose={close} fields={{}} serverRunning />);
      const schedule = inLanguage(<ScheduleModal isOpen onClose={close} config={{}} />);
      expect(props).toContain(text.propsRestartNotice);
      expect(schedule).toContain(text.schedAppliesNow);
      expect(props).toContain('for="props-server-name"');
      expect(schedule).toContain('for="sched-interval"');
    });

    it('Carpeta de backups mantiene la ayuda sobre los archivos existentes', () => {
      const html = inLanguage(<BackupLocationModal location={{ backup_dir: 'D:\\Backups\\Servidor', default_backup_dir: 'D:\\Backups\\Servidor' }} onClose={close} onSaved={close} />);
      expect(html).toContain(text.backupDirHelp);
      expect(html).toContain('for="backup-dir-root"');
    });

    it('el actualizador BDS conserva protección, versión anterior y acciones', () => {
      const html = inLanguage(<UpdateModal isOpen onClose={close} updateInfo={{ has_update: true, latest_version: '1.21.110', current_version: '1.21.100', has_previous: true, previous_version: '1.21.90' }} />);
      for (const key of ['protection1', 'protection2', 'rollbackTitle', 'rollbackNow', 'updateNow']) expect(html).toContain(text[key]);
      expect(html).toContain('v1.21.90');
    });

    it('la suite se distingue de BDS sin repetir el nombre del producto', () => {
      const update = { info: { state: 'available', has_update: false }, progress: { phase: 'idle' }, setOpen: close };
      const html = inLanguage(<SuiteUpdateModal update={update} />);
      expect(html).toContain(text.suiteUpdateSeparate);
      expect(html).toContain(text.suiteUpToDate);
      expect(html).not.toContain('eyebrow');
    });
  });
}
