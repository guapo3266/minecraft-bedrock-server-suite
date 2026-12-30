import Modal from './Modal';
import { DialogHeading } from './DialogParts';
import GlassSelect from './GlassSelect';
import { useI18n } from '../i18n.jsx';

export default function Appearance({ open, onClose, appearance, glassStatus }) {
  const { t } = useI18n();
  const { settings: s, update, url, busy, chooseImage, reset, effectiveEffects, reducedMotion } = appearance;
  if (!open) return null;
  const sliders = [
    ['zoom', 'appearanceZoom', 25, 180], ['x', 'appearanceX', 0, 100],
    ['y', 'appearanceY', 0, 100], [s.theme === 'dark' ? 'darkShade' : 'lightShade', 'appearanceShade', 0, 70]
  ];
  const effectsNotice = reducedMotion ? 'appearanceSystemReduced'
    : url && effectiveEffects === 'full' && glassStatus === 'fallback' ? 'appearanceGlassFallback' : null;
  const selector = (key, labelKey, choices) => <div className="field">
    <label htmlFor={`appearance-${key}`}>{t(labelKey)}</label>
    <GlassSelect id={`appearance-${key}`} label={t(labelKey)} value={s[key]}
      options={choices.map(([id, key]) => ({ id, label: t(key) }))} onChange={value => update(key, value)} />
  </div>;
  const slider = (key, labelKey, min, max, hint) => <div className="field" key={key}>
    <label htmlFor={`appearance-${key}`}><span>{t(labelKey)}</span><output htmlFor={`appearance-${key}`}>{s[key]} %</output></label>
    <input id={`appearance-${key}`} type="range" min={min} max={max} value={s[key]}
      aria-label={t(labelKey)} onChange={event => update(key, Number(event.target.value))} aria-describedby={hint ? `appearance-${key}-hint` : undefined} />
    {hint && <small id={`appearance-${key}-hint`}>{t(hint)}</small>}
  </div>;
  const close = () => { if (!busy) onClose(); };
  return <Modal onClose={close} label={t('appearanceTitle')}>
    <DialogHeading title={t('appearanceTitle')} onClose={onClose} disabled={busy} />
    <div className="dialog-body appearance-content">
      <p>{t('appearanceLocal')}</p>
      {url && <div className="appearance-preview">
        <img src={url} alt={t('appearancePreview')} style={{ objectFit: s.fit, objectPosition: `${s.x}% ${s.y}%`,
          transform: `scale(${s.zoom / 100})`, transformOrigin: `${s.x}% ${s.y}%` }} />
      </div>}
      <div className="field">
        <label htmlFor="background-file">{t('appearanceImage')}</label>
        <input id="background-file" type="file" accept="image/jpeg,image/png,image/webp" disabled={busy}
          aria-describedby="background-file-hint" onChange={event => { chooseImage(event.target.files[0]); event.target.value = ''; }} />
        <small id="background-file-hint">{t('appearanceImageHint')}</small>
      </div>
      <div className="form-grid">
        {selector('theme', 'appearanceTheme', [['dark', 'appearanceDark'], ['light', 'appearanceLight']])}
        {selector('effects', 'appearanceEffects', [['full', 'appearanceFull'], ['reduced', 'appearanceReduced']])}
        {/* El resto solo actúa sobre una foto: sin ella no hay nada que ajustar. */}
        {url && selector('fit', 'appearanceFit', [['contain', 'appearanceContain'], ['cover', 'appearanceCover']])}
        {url && selector('backgroundMode', 'appearanceTreatment', [['integrated', 'appearanceIntegrated'], ['free', 'appearanceFree']])}
      </div>
      {effectsNotice && <p className="muted" role="status">{t(effectsNotice)}</p>}
      {url && <>
        <label className="checkbox-label"><input type="checkbox" checked={s.readability}
          onChange={event => update('readability', event.target.checked)} />{t('appearanceReadability')}</label>
        {slider('transparency', 'appearanceTransparency', 0, 100, s.readability ? 'appearanceTransparencyProtected' : null)}
        <div className="form-grid">{sliders.map(([key, label, min, max]) => slider(key, label, min, max))}</div>
      </>}
    </div>
    <div className="dialog-actions">
      {url && <button type="button" className="button" onClick={reset} disabled={busy}>{t('appearanceReset')}</button>}
      <button type="button" className="button primary" onClick={onClose} disabled={busy}>{t(busy ? 'appearancePreparing' : 'appearanceDone')}</button>
    </div>
  </Modal>;
}
