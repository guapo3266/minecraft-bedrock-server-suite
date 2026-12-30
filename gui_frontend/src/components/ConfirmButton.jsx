import { useEffect, useRef, useState } from 'react';

// Botón con pausa tras pulsarlo: evita enviar dos veces la misma acción.
export default function ConfirmButton({ children, onClick, disabled = false, cooldownMs = 1200, className = '', ...props }) {
  const [coolingDown, setCoolingDown] = useState(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const handleClick = async event => {
    if (disabled || coolingDown) return;
    setCoolingDown(true);
    try { await onClick?.(event); }
    finally { timer.current = setTimeout(() => setCoolingDown(false), cooldownMs); }
  };
  return <button type="button" className={`button ${className}`} disabled={disabled || coolingDown}
    aria-busy={coolingDown || undefined} onClick={handleClick} {...props}>{children}</button>;
}
