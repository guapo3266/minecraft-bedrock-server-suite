import { Fragment, useEffect, useId, useState } from 'react';
import { createPortal } from 'react-dom';
import useActionMenu from '../hooks/useActionMenu';

// Botón con menú de acciones: cabecera, comandos rápidos, jugadores y backups.
// El menú va en un portal a body: ni el scroll de las tablas lo recorta ni el
// vidrio de la hoja desvía su position:fixed.
export default function ActionMenu({ label, triggerLabel = label, triggerProps = {}, className = '', items, width = 232, children, onOpenChange }) {
  const id = useId();
  const [position, setPosition] = useState(null);
  const open = position !== null;
  const { menuRef, triggerRef, closeMenu } = useActionMenu(open, () => setPosition(null));
  useEffect(() => { onOpenChange?.(open); }, [open, onOpenChange]);

  const toggle = event => {
    if (open) { closeMenu(); return; }
    const rect = event.currentTarget.getBoundingClientRect();
    const height = items.length * (window.matchMedia('(pointer: coarse), (max-width: 900px)').matches ? 44 : 38) + 32;
    const top = rect.bottom + height + 12 <= window.innerHeight ? rect.bottom + 4 : Math.max(8, rect.top - height - 4);
    setPosition({ top, width, left: Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8)),
      maxHeight: `calc(100dvh - ${top + 8}px)` });
  };
  const run = action => { closeMenu(true); action?.(); };

  return <>
    <button ref={triggerRef} type="button" className={`button ${className}`} aria-label={triggerLabel} aria-haspopup="menu"
      aria-expanded={open} aria-controls={open ? id : undefined} onClick={toggle} {...triggerProps}>{children}</button>
    {open && createPortal(<div ref={menuRef} id={id} className="glass-menu" role="menu" aria-label={label} style={position}>
      {items.map(item => {
        const Tag = item.href ? 'a' : 'button';
        const own = item.href ? { href: item.href } : { type: 'button', disabled: item.disabled };
        return <Fragment key={item.id}>
          {item.separator && <div className="menu-separator" role="separator" />}
          <Tag {...own} role="menuitem" tabIndex={-1} onClick={() => run(item.onSelect)}
            className={`menu-action ${item.danger ? 'danger' : ''} ${item.className || ''}`}>
            <span lang={item.lang}>{item.label}</span>{item.badge && <span className="menu-badge">{item.badge}</span>}
          </Tag>
        </Fragment>;
      })}
    </div>, document.body)}
  </>;
}
