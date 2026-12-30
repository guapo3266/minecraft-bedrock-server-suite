import { useI18n } from '../i18n.jsx';
import { SECTIONS } from '../navigation.js';

// Secciones de la cabecera: flechas, Inicio y Fin cambian de pestaña.
export default function SectionTabs({ active, onChange, counts }) {
  const { t } = useI18n();
  const change = id => { onChange(id); document.querySelector('.main-content')?.scrollTo({ top: 0 }); };
  const keydown = event => {
    const index = SECTIONS.findIndex(section => section.id === active);
    const offset = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    const next = offset ? SECTIONS[(index + offset + SECTIONS.length) % SECTIONS.length]
      : event.key === 'Home' ? SECTIONS[0] : event.key === 'End' ? SECTIONS.at(-1) : null;
    if (next) { event.preventDefault(); change(next.id); document.getElementById(`${next.id}-tab`)?.focus(); }
  };
  return <nav className="section-tabs" role="tablist" aria-label={t('sections')} onKeyDown={keydown}>
    {SECTIONS.map(({ id, label }) => <button type="button" key={id} id={`${id}-tab`} role="tab"
      aria-label={t(label)} aria-selected={active === id} aria-controls={`${id}-panel`} tabIndex={active === id ? 0 : -1}
      onClick={() => change(id)}>{t(label)}{counts[id] > 0 && <span className="tab-count">{counts[id]}</span>}</button>)}
  </nav>;
}
