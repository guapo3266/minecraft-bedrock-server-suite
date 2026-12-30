// Historial de un recurso: una línea, sin relleno ni ejes. El texto alternativo
// da el mínimo y el máximo, que es lo que se busca al mirarla.
export default function Sparkline({ values, label }) {
  if (values.length < 2) return null;
  const max = Math.max(...values), min = Math.min(...values), range = max - min || 1;
  const points = values.map((value, index) =>
    `${(index / (values.length - 1) * 100).toFixed(2)},${(100 - (value - min) / range * 100).toFixed(2)}`).join(' ');
  return <svg className="metric-history" viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={label}>
    <title>{label}</title>
    <polyline points={points} />
  </svg>;
}
