import { useState } from 'react';
import { useI18n } from '../i18n.jsx';

function CopyButton({ value, name }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    let ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(value);
        ok = true;
      }
    } catch {
      ok = false;
    }
    if (!ok) {
      // Contexto no seguro (la GUI LAN se abre via http://IP, donde
      // navigator.clipboard no existe): fallback clasico con textarea
      // temporal. Antes el click moria en silencio.
      try {
        const ta = document.createElement('textarea');
        ta.value = value;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch {
        ok = false;
      }
    }
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };
  return <button type="button" className="text-link" onClick={copy} aria-label={`${t(copied ? 'copied' : 'copy')}: ${name}`}>
    {t(copied ? 'copied' : 'copy')}</button>;
}

export default function ConnectivityCard({ connectivity, onRefresh }) {
  const { t } = useI18n();
  const port = connectivity?.port || '19132';
  const address = (ip) => ip ? `${ip}:${port}` : '';
  const rows = [
    { name: t('inviteLan'), value: address(connectivity?.lan_ip), empty: '—' },
    { name: t('inviteInternet'), value: address(connectivity?.public_ip), empty: t('ipPublicUnavailable') }
  ];
  return <section className="side-section" aria-label={t('inviteTitle')}>
    <div className="side-heading">
      <h2>{t('inviteTitle')}</h2>
      <button type="button" className="text-link" onClick={onRefresh}>{t('refresh')}</button>
    </div>
    {rows.map(({ name, value, empty }) => <div className="data-row address-row" key={name}>
      <strong>{name}</strong>{value && <CopyButton value={value} name={name} />}
      <p className="break">{value || empty}</p>
    </div>)}
    <p className="side-note">{t('inviteOutside', { port })}</p>
  </section>;
}
