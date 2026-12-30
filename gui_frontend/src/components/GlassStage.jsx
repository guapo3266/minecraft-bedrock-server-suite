import { useEffect, useRef } from 'react'
import { paintBackground } from '../appearance/background'
import { createReadability } from '../appearance/readability'

const CONFIG = JSON.stringify({ refraction: 0.55, blurAmount: 1, chromAberration: 0.03, edgeHighlight: 0.05, specular: 0, fresnel: 0.3, zRadius: 16,
  tintStrength: 0, cornerRadius: 14, distortion: 0, floating: false, button: false })

// Foto del usuario y vidrio de la hoja. Solo se monta cuando hay una imagen:
// sin ella la interfaz es un fondo liso y no carga WebGL.
export default function GlassStage({ settings, imageUrl, sheetRef, onStatus }) {
  const rootRef = useRef(null), canvasRef = useRef(null), surfaceRef = useRef(null)
  const engine = useRef(null), image = useRef(null), scheduleRef = useRef(null)
  const settingsRef = useRef(settings)
  const { zoom, x, y, darkShade, lightShade, fit, theme, backgroundMode } = settings
  useEffect(() => {
    settingsRef.current = { zoom, x, y, darkShade, lightShade, fit, theme, backgroundMode }
    scheduleRef.current?.()
  }, [zoom, x, y, darkShade, lightShade, fit, theme, backgroundMode])
  useEffect(() => {
    let active = true
    image.current = null
    if (!imageUrl) { scheduleRef.current?.(); return }
    const next = new Image()
    next.onload = () => { if (active) { image.current = next; scheduleRef.current?.() } }
    next.onerror = () => { if (active) scheduleRef.current?.() }
    next.src = imageUrl
    return () => { active = false }
  }, [imageUrl])
  useEffect(() => {
    let frame = 0
    const draw = () => {
      frame = 0
      paintBackground(canvasRef.current, settingsRef.current, image.current)
      const sheet = sheetRef.current, surface = surfaceRef.current
      if (sheet && surface) {
        const rect = sheet.getBoundingClientRect()
        Object.assign(surface.style, { left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` })
      }
      engine.current?.markChanged(canvasRef.current)
      engine.current?.markChanged()
      rootRef.current.dispatchEvent(new Event('suite-backdrop-change'))
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(draw) }
    scheduleRef.current = schedule
    const observer = new ResizeObserver(schedule)
    if (sheetRef.current) observer.observe(sheetRef.current)
    observer.observe(rootRef.current)
    window.addEventListener('resize', schedule)
    draw()
    return () => { observer.disconnect(); window.removeEventListener('resize', schedule); cancelAnimationFrame(frame); scheduleRef.current = null }
  }, [sheetRef])
  useEffect(() => {
    const controller = createReadability(rootRef.current, canvasRef.current, sheetRef.current, settings.readability, settings.theme)
    return () => controller.destroy()
  }, [sheetRef, settings.readability, settings.theme])
  useEffect(() => {
    if (settings.effects === 'reduced') { onStatus('reduced'); return }
    let canceled = false, instance = null, timer = 0
    const dispose = () => { instance?.destroy(); if (engine.current === instance) engine.current = null }
    const visibility = () => { if (document.hidden) instance?.pause(); else instance?.resume() }
    const lost = () => {
      if (canceled) return
      canceled = true; clearTimeout(timer)
      document.removeEventListener('visibilitychange', visibility)
      instance?.renderer.canvas.removeEventListener('webglcontextlost', lost)
      dispose(); onStatus('fallback')
    }
    onStatus('loading')
    timer = setTimeout(lost, 3000)
    import('../vendor/liquidglass').then(async ({ LiquidGlass }) => {
      if (canceled) return
      instance = new LiquidGlass({ root: rootRef.current, glassElements: [surfaceRef.current] })
      engine.current = instance
      await instance.start()
      if (canceled) { dispose(); return }
      clearTimeout(timer)
      instance.renderer.canvas.addEventListener('webglcontextlost', lost)
      document.addEventListener('visibilitychange', visibility)
      visibility(); scheduleRef.current?.(); onStatus('ready')
    }).catch(() => { if (!canceled) lost() })
    return () => {
      canceled = true; clearTimeout(timer)
      document.removeEventListener('visibilitychange', visibility)
      instance?.renderer.canvas.removeEventListener('webglcontextlost', lost)
      dispose()
    }
  }, [settings.effects, onStatus])
  return <div className="glass-stage" ref={rootRef} aria-hidden="true"><canvas ref={canvasRef}/><div className="glass-surface" ref={surfaceRef} data-config={CONFIG}/></div>
}
