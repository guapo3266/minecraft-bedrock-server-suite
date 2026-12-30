import { imageLayout } from './imageLayout'

const layers = new WeakMap()
function drawFeatheredImage(canvas, ctx, image, frame, width, height, dpr) {
  let layer = layers.get(canvas)
  if (!layer) { layer = document.createElement('canvas'); layers.set(canvas, layer) }
  layer.width = canvas.width; layer.height = canvas.height
  const lc = layer.getContext('2d')
  lc.scale(dpr, dpr)
  lc.drawImage(image, frame.x, frame.y, frame.width, frame.height)
  const edge = Math.min(80, Math.max(16, Math.min(frame.width, frame.height) * .08))
  lc.globalCompositeOperation = 'destination-in'
  for (const [x1,y1,x2,y2,start,end] of [
    [frame.x,0,frame.x+edge,0,0,1], [frame.x+frame.width-edge,0,frame.x+frame.width,0,1,0],
    [0,frame.y,0,frame.y+edge,0,1], [0,frame.y+frame.height-edge,0,frame.y+frame.height,1,0],
  ]) {
    const mask = lc.createLinearGradient(x1,y1,x2,y2)
    mask.addColorStop(0, `rgba(0,0,0,${start})`); mask.addColorStop(1, `rgba(0,0,0,${end})`)
    lc.fillStyle = mask; lc.fillRect(0,0,width,height)
  }
  ctx.drawImage(layer, 0, 0, width, height)
}

export function paintBackground(canvas, settings, image) {
  const width = window.innerWidth, height = window.innerHeight, dpr = Math.min(window.devicePixelRatio || 1, 2)
  canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr)
  const ctx = canvas.getContext('2d')
  ctx.scale(dpr, dpr)
  const dark = settings.theme === 'dark'
  ctx.fillStyle = dark ? '#141414' : '#e7e7e7'; ctx.fillRect(0, 0, width, height)
  if (!image) return // aún se está decodificando
  const frame = imageLayout(width, height, image.width, image.height, settings)
  if (settings.backgroundMode === 'free') ctx.drawImage(image, frame.x, frame.y, frame.width, frame.height)
  else drawFeatheredImage(canvas, ctx, image, frame, width, height, dpr)
  if (settings.backgroundMode !== 'free') {
    const color = dark ? '20,20,20' : '231,231,231'
    const fade = ctx.createLinearGradient(0, 0, 0, height)
    for (const [offset, alpha] of [[0, .02], [.25, .15], [.55, .62], [.85, .94], [1, 1]]) {
      fade.addColorStop(offset, `rgba(${color},${alpha})`)
    }
    ctx.fillStyle = fade; ctx.fillRect(0, 0, width, height)
  }
  ctx.fillStyle = `rgba(0,0,0,${(dark ? settings.darkShade : settings.lightShade) / 100})`; ctx.fillRect(0, 0, width, height)
}
