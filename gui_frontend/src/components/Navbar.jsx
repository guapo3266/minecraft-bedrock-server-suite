import { useEffect, useRef, useState } from 'react';
import { useI18n } from '../i18n.jsx';
import ActionMenu from './ActionMenu';
import AppearanceTip from './AppearanceTip';

const APPEARANCE_TIP_KEY = 'bedrock-appearance-tip-seen';

// Marca, secciones (children) y acciones. Personalizar siempre está a la vista;
// lo que se usa de vez en cuando queda en el menú.
export default function Navbar({ children, onOpenUpdate, onOpenProps, onOpenSchedule, onOpenSuiteUpdate, suiteUpdateAvailable = false,
  onOpenAppearance, onOpenAbout, showServerActions = true, appearanceTipEnabled = false }) {
  const { t, lang, setLang } = useI18n();
  const [menuOpen, setMenuOpen] = useState(false);
  const appearanceRef = useRef(null);
  const [tipDismissed, setTipDismissed] = useState(() => {
    try { return localStorage.getItem(APPEARANCE_TIP_KEY) === '1'; }
    catch { return false; }
  });
  const showTip = appearanceTipEnabled && !tipDismissed && !menuOpen;
  useEffect(() => {
    if (showTip) {
      try { localStorage.setItem(APPEARANCE_TIP_KEY, '1'); }
      catch { /* El consejo sigue siendo descartable en esta sesión. */ }
    }
  }, [showTip]);
  const dismissTip = () => {
    setTipDismissed(true);
    try { localStorage.setItem(APPEARANCE_TIP_KEY, '1'); }
    catch { /* No bloquear personalización si el almacenamiento está deshabilitado. */ }
  };
  const customize = () => {
    appearanceRef.current?.focus({ preventScroll: true });
    dismissTip();
    onOpenAppearance();
  };

  const other = lang === 'es' ? 'en' : 'es';
  const menuItems = [
    ...(showServerActions ? [
      // En pantallas estrechas Configuración no cabe en la cabecera.
      { id: 'settings', label: t('settings'), onSelect: onOpenProps, className: 'narrow-only' },
      { id: 'schedule', label: t('schedMenu'), onSelect: onOpenSchedule },
      { id: 'update', label: t('updateBds'), onSelect: onOpenUpdate }
    ] : []),
    { id: 'suiteUpdate', separator: showServerActions, label: t('suiteUpdateTitle'), onSelect: onOpenSuiteUpdate,
      badge: suiteUpdateAvailable ? t('suiteUpdateBadge') : null },
    { id: 'language', label: t('switchLanguage'), lang: other, onSelect: () => setLang(other) },
    { id: 'about', label: t('aboutTitle'), onSelect: onOpenAbout }
  ];

  return <header className="app-header">
    <strong className="brand">Bedrock Suite</strong>
    {children}
    <div className="header-actions">
      <button ref={appearanceRef} type="button" className="button" onClick={customize}
        aria-describedby={showTip ? 'appearance-tip-body' : undefined}>{t('appearanceCustomize')}</button>
      {showServerActions && <button type="button" className="button wide-only" onClick={onOpenProps}>{t('settings')}</button>}
      <ActionMenu label={t('moreActions')} items={menuItems} width={264} className="nav-more" onOpenChange={setMenuOpen}>
        {t('more')}
        {suiteUpdateAvailable && <span className="suite-update-dot" title={t('suiteUpdateBadge')} aria-hidden="true" />}
      </ActionMenu>
    </div>
    {showTip && <AppearanceTip anchorRef={appearanceRef} onDismiss={dismissTip} onCustomize={customize} />}
  </header>;
}
