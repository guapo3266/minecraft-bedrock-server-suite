import { useState, useEffect, lazy, Suspense } from 'react';
import PlayersPanel from './PlayersPanel';
import BackupsPanel from './BackupsPanel';
import { useI18n } from '../i18n.jsx';

const AddonsPanel = lazy(() => import('./AddonsPanel'));

// Jugadores, Backups y Addons. Cada sección se monta al visitarla y queda
// montada: al volver conserva su filtro, sus avisos y su desplazamiento.
export default function ManagementPanels({ active, players = [], playersData, backups, onRefreshBackups, onRefreshPlayers, isRunning }) {
  const { t } = useI18n();
  const [visited, setVisited] = useState([]);
  useEffect(() => {
    setVisited(previous => previous.includes(active) ? previous : [...previous, active]);
  }, [active]);
  const panels = {
    players: () => <PlayersPanel players={players} playersData={playersData} isRunning={isRunning} onRefreshPlayers={onRefreshPlayers} />,
    backups: () => <BackupsPanel backups={backups} onRefresh={onRefreshBackups} isRunning={isRunning} />,
    addons: () => <Suspense fallback={<p role="status" className="panel-bar">{t('addonsLoading')}</p>}><AddonsPanel /></Suspense>
  };
  return Object.entries(panels).map(([id, render]) => <div key={id} id={`${id}-panel`} className="section-panel" role="tabpanel"
    aria-labelledby={`${id}-tab`} hidden={active !== id}>{(active === id || visited.includes(id)) && render()}</div>);
}
