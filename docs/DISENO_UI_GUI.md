# Guía de diseño de la GUI

**Actualizada:** 2026-12-29 · **Alcance:** `gui_frontend/` · **Estado:** vigente. Léela antes de crear o cambiar un componente.

## 1. La idea

Un panel de administración sobrio: **una sola superficie dividida por líneas
finas**, lo importante arriba y el color solo cuando significa algo. El orden, la
letra y el espacio hacen el trabajo; no hay tarjetas flotantes, degradados,
brillos ni iconos decorativos.

Si dudas si un elemento hace falta, quítalo y mira si alguien lo echaría de menos.

## 2. Estructura

```
Cabecera     Bedrock Suite · secciones · Personalizar · Configuración · Más
Franja       estado · quién juega · último backup · acciones
Sección      Servidor (consola + recursos y conexión) | Jugadores | Backups | Addons
```

- La **franja de estado** (`StatusStrip.jsx`) se ve en todas las secciones y
  responde a tres preguntas: ¿está en línea?, ¿quién juega?, ¿cuándo fue el
  último backup? En pantallas estrechas, fuera de Servidor, se reduce al estado y
  las acciones.
- **Solo se muestran las acciones posibles**, y una sola va destacada: *Iniciar*
  con el servidor apagado, *Crear backup* con el servidor encendido.
- La cabecera deja a la vista lo frecuente. Programación, actualizaciones, idioma
  y Acerca de van en **Más**. **Personalizar** nunca se esconde.
- Las listas (jugadores, backups) son tablas. Las acciones de una fila van como
  texto a la derecha; las que no caben o son delicadas, en el menú de la fila.
- La consola sigue montada al cambiar de sección y al expandirla: conserva
  filtros, borrador, historial y lectura en pausa.

## 3. Color

Los valores viven en `src/index.css`. Un componente usa siempre la variable, nunca
un color escrito a mano.

| Variable | Uso |
|---|---|
| `--bg` / `--pop` | fondo de la hoja / menús, diálogos y avisos |
| `--text` / `--muted` | texto principal / secundario |
| `--line` / `--field` | líneas divisorias / borde de campos |
| `--hover` / `--selected` | relleno de campo o fila señalada / opción elegida |
| `--acc` | enlaces, comandos en la consola y foco del teclado |
| `--primary` / `--primary-fg` | botón destacado y su texto |
| `--green` | en línea, jugador dentro, resultado correcto |
| `--amber` | aviso, reconectando, arrancando |
| `--red` | error, disco bajo, eliminar |
| `--series` | líneas de las gráficas |

- **Verde, ámbar y rojo indican un estado.** No se usan para decorar ni para
  distinguir secciones, y siempre los acompaña un texto.
- Cada texto debe alcanzar **4.5:1** sobre `--bg`, `--pop` y el relleno `--hover`,
  en los dos temas. `tests/appearance.test.js` lee las variables del CSS y falla
  si un cambio lo incumple.

## 4. Letra y espacio

- **Inter** para la interfaz y **JetBrains Mono** solo para la consola y las rutas
  de archivo. Las dos van dentro del proyecto: nada de CDN.
- Texto base de 14 px. El estado del servidor es el único título grande; los demás
  títulos se distinguen por peso, no por tamaño ni por mayúsculas.
- Cifras tabulares (`tabular-nums`) para que los números no bailen al actualizarse.
- Las secciones se separan con espacio y una línea de 1 px, no con cajas.

## 5. Piezas compartidas

| Pieza | Para qué |
|---|---|
| `Modal.jsx` + `DialogParts.jsx` | todo diálogo: título, cuerpo, resultado, interruptor y confirmación (`ConfirmDialog`) |
| `ActionMenu.jsx` + `hooks/useActionMenu.js` | todo menú: flechas, Inicio/Fin, Escape y foco de vuelta al botón |
| `ConfirmButton.jsx` | acciones directas, con una pausa breve contra el doble clic |
| `GlassSelect.jsx` | listas desplegables |
| `SectionTabs.jsx` | secciones de la cabecera |

La lógica sin interfaz vive en módulos aparte y se prueba con vitest:
`statusLogic.js` (estado, duraciones, fechas), `playersLogic.js`,
`commandLogic.js`, `addonsLogic.js`, `bdsUpdateLogic.js`, `suiteUpdateLogic.js` y
`setupLogic.js`.

## 6. Foto de fondo y vidrio

- **Sin foto**, el fondo es liso y no se carga WebGL.
- **Con foto**, la hoja completa es un solo vidrio (`GlassStage.jsx`) y el
  diálogo Apariencia muestra los ajustes de la foto. Los menús, los diálogos y los
  avisos siempre son opacos.
- **Lectura protegida** calcula cuánta opacidad necesita la hoja para mantener el
  4.5:1 sobre esa foto (`appearance/readability.js`). `SHEET` repite tres
  variables del CSS; una prueba comprueba que coinciden.
- Si WebGL falla, o el sistema pide menos movimiento, queda un vidrio de CSS.

## 7. Movimiento

Solo transiciones cortas de color y de opacidad, y la entrada de los diálogos.
Nada se mueve por adorno. `prefers-reduced-motion` las desactiva todas.

## 8. Textos

- Todo texto visible pasa por `t()` en `src/i18n.jsx`, en español y en inglés, con
  la misma clave y los mismos marcadores.
- Español neutro con tuteo. Frases cortas que digan qué pasa y qué hacer.
- No se afirma lo que no se sabe: sin conexión con el panel, la franja no dice si
  el servidor está encendido ni quién está dentro.
- Confirmar solo lo delicado: detener, reiniciar, restaurar, eliminar, expulsar y
  volver a la versión anterior.

## 9. Pantallas estrechas y accesibilidad

- Hasta 900 px todo pasa a una columna y Configuración entra en **Más**.
- Con pantalla táctil, o hasta 900 px, los controles miden al menos 44 px de alto.
- Ninguna sección se desborda a lo ancho entre 320 y 1440 px. Mide también
  `.main-content`: el ancho del documento no delata un desborde interior.
- Todo se maneja con el teclado y el foco siempre se ve.

## 10. Antes de dar un cambio por bueno

1. `npm run lint`, `npm test` y `npm run build` en `gui_frontend/`.
2. `appearance-browser-check.py` (ver [`gui_frontend/README.md`](../gui_frontend/README.md)):
   recorre la interfaz compilada con datos ficticios y mide el contraste en pantalla.
3. Míralo tú en claro, en oscuro, con foto y a 375 px de ancho.
