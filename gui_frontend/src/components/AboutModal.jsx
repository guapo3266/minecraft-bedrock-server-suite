import Modal from './Modal';
import { DialogHeading } from './DialogParts';
import { useI18n } from '../i18n.jsx';
import { version } from '../../../version.json';

export default function AboutModal({ onClose }) {
  const { t } = useI18n();
  return <Modal onClose={onClose} label={t('aboutTitle')} className="small">
    <DialogHeading title="Minecraft Bedrock Server Suite" onClose={onClose} />
    <div className="dialog-body">
      <p>{t('suiteVersion')}: <strong>{version}</strong></p>
      <p className="muted">{t('localManagement')}</p>
      <p className="muted">Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.</p>
    </div>
  </Modal>;
}
