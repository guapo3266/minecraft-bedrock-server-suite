import { X, Check, TriangleAlert } from 'lucide-react';
import Modal from './Modal';
import { useI18n } from '../i18n.jsx';

export function DialogHeading({ title, onClose, disabled = false }) {
  const { t } = useI18n();
  return <div className="dialog-heading">
    <h2>{title}</h2>
    <button type="button" className="button quiet icon-button" aria-label={t('close')} onClick={onClose} disabled={disabled}><X size={18} /></button>
  </div>;
}

// Resultado de una acción: lo anuncia el lector de pantalla sin mover el foco.
export function Feedback({ result, className = '' }) {
  if (!result) return null;
  const Icon = result.ok ? Check : TriangleAlert;
  return <div aria-live="polite" className={`feedback ${result.ok ? 'ok' : 'error'} ${className}`}>
    <Icon size={16} aria-hidden="true" />
    <div><p>{result.message}</p>{result.note && <p className="muted">{result.note}</p>}</div>
  </div>;
}

// Interruptor accesible; la etiqueta visible lo nombra con htmlFor.
export function Switch({ id, on, onChange }) {
  return <button type="button" id={id} role="switch" aria-checked={on} className="switch" onClick={() => onChange(!on)} />;
}

// Confirmación de una acción que desconecta gente o borra datos. `busy` impide
// cerrar mientras trabaja (cerrar no la cancelaría); con `result` correcto solo
// queda cerrar: no se puede repetir la acción por error.
export function ConfirmDialog({ title, children, confirmLabel, onConfirm, onClose, result = null, danger = true, busy = false }) {
  const { t } = useI18n();
  const finished = Boolean(result?.ok);
  const close = () => { if (!busy) onClose(); };
  return <Modal onClose={close} label={title} className="small">
    <DialogHeading title={title} onClose={close} disabled={busy} />
    <div className="dialog-body">{children}<Feedback result={result} className="dialog-note" /></div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={close} disabled={busy}>{t(finished || !confirmLabel ? 'close' : 'cancel')}</button>
      {confirmLabel && !finished && <button type="button" className={`button ${danger ? 'danger-fill' : 'primary'}`}
        onClick={onConfirm} disabled={busy}>{confirmLabel}</button>}
    </div>
  </Modal>;
}
