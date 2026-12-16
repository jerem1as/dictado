# 📱 Botón de dictado en PhoneBox

[PhoneBox](https://github.com/ersinkoc/phonebox) convierte un teléfono o una tablet en un panel de control de la PC.
Con esta integración, el panel muestra un botón de 1×1:

- un toque empieza a dictar;
- otro toque termina;
- el texto queda en el portapapeles **de la PC**, igual que con el atajo.

<p align="center"><img src="img/phonebox.png" width="760" alt="Estados del botón de PhoneBox: listo, escuchando, sin audio, transcribiendo, copiado, sin voz y apagado"></p>

El botón muestra en todo momento lo que está pasando, sin importar si el dictado se empezó desde la tablet, con
<kbd>Meta</kbd>+<kbd>Alt</kbd>+<kbd>D</kbd> o desde la bandeja.

| Estado | Se ve | Un toque… |
|---|---|---|
| Listo | 🎙️ verde agua · «Dictar» | empieza a dictar |
| Escuchando | rojo con latido · ⏹ · cronómetro · barra hasta el corte automático (`max_seconds`) | termina |
| Sin audio | naranja · «Sin audio» (no llega sonido del micrófono) | termina |
| Transcribiendo / cargando Whisper | anillo naranja girando | empieza otro dictado |
| Resultado (unos 2 s) | ✓ «Copiado» · ✕ «Sin voz» · ✕ «Cancelado» · ! «Error» | empieza a dictar |
| Apagado | micrófono tachado, atenuado (dictado no está corriendo) | nada |
| Sin respuesta | ! «Sin resp.» si la PC no contestó en 4 s | — |

Se graba con el micrófono de la PC: la tablet es solo el botón.

## Instalación

Requisitos: dictado instalado (`./install.sh`) y el agente de PhoneBox corriendo en la misma PC.

```bash
python3 phonebox/instalar.py --listar                    # páginas, sus ids y celdas libres
python3 phonebox/instalar.py                             # primer lugar libre de la página de inicio
python3 phonebox/instalar.py --pagina ID --x 4 --y 0     # en un lugar concreto (columna 0-11, fila 0-5)
```

Después reiniciá dictado para que empiece a publicar su estado: `dictado quit && dictado`.

El instalador:

- **agrega dos accesos directos** en la PC (*Ajustes › Accesos directos*):

  | id | Comando |
  |---|---|
  | `dictado-iniciar` | `dictado start` |
  | `dictado-terminar` | `dictado stop` |

- **agrega un widget Custom HTML** de 1×1 con el contenido de `phonebox/widget.html`. Después podés moverlo o
  agrandarlo desde el panel, y el botón se adapta al tamaño;
- **guarda una copia** de la configuración de PhoneBox en `~/.config/PhoneBox/config.json.antes-dictado` antes de
  la primera escritura;
- **escribe como el panel de administración**: `GET` y `PUT /api/settings` con `X-Config-Version`. Si otro
  programa guarda al mismo tiempo, vuelve a leer y reintenta.

Volver a correrlo, por ejemplo después de actualizar dictado, solo reemplaza el HTML del widget y los comandos. El
widget queda donde lo dejaste.

Para quitarlo: `python3 phonebox/instalar.py --quitar`. Saca el widget y los dos accesos directos.

### A mano, sin el instalador

1. En *Ajustes › Accesos directos*, creá los dos accesos de la tabla de arriba:
   - en *Comando* va la ruta completa de `dictado` (`which dictado`, normalmente `~/.local/bin/dictado` expandido);
   - en *Argumentos* va `start` o `stop`.
2. Agregá a una página un widget **Custom HTML** y pegá el contenido de `phonebox/widget.html`.

## Cómo funciona

```
 TABLET   widget Custom HTML (phonebox/widget.html)
            │  toque → phonebox.run('dictado-iniciar' | 'dictado-terminar')
            ▼
 PC       agente PhoneBox ──ejecuta──► dictado start | stop
                                          │  socket local (el mismo canal que «dictado toggle»)
                                          ▼
          app dictado ── graba, transcribe, copia al portapapeles, guarda la nota
                                          │  en cada cambio de estado (dictado/phonebox.py)
                                          ▼
          POST http://127.0.0.1:<puerto>/api/push/dictado?ttl=150  ──►  phonebox.on('push') en el widget
```

El widget de PhoneBox es un `iframe` aislado (`sandbox="allow-scripts"`) y no puede llamar a la PC directamente.
Usa los dos caminos que PhoneBox ofrece:

- **Ida:** `phonebox.run(id)` ejecuta un acceso directo, que es un comando fijo definido en la PC. Desde la tablet no
  se puede ejecutar nada más.
- **Vuelta:** la app publica su estado como *pushed value* en la clave `dictado`, y el widget lo recibe con
  `phonebox.on('push', …)`.

El widget manda `start` o `stop` según el estado que muestra, en vez de `toggle`. Así, un doble toque o un toque que
llega tarde no corta ni reinicia una grabación sin querer: `start` mientras graba no hace nada. Mientras espera la
respuesta de la PC, el botón queda atenuado e ignora toques nuevos.

### El estado publicado

`dictado/phonebox.py` publica, en la clave `dictado`:

```json
{"estado": "escuchando", "segundos": 0, "max": 900, "sin_audio": false, "resultado": "copiado", "n": 3}
```

| Campo | Qué es |
|---|---|
| `estado` | `listo`, `escuchando`, `transcribiendo`, `cargando` (Whisper cargándose) o `error` (Whisper no disponible) |
| `segundos` | Lo grabado al momento del envío. El widget sigue contando por su cuenta: no se publica cada segundo |
| `max` | `max_seconds`, para la barra de progreso |
| `sin_audio` | Hace más de 2 s que no llega audio del micrófono |
| `resultado` / `n` | Cómo terminó el último dictado (`copiado`, `guardado`, `sin_voz`, `cancelado`, `error`) y un contador que sube con cada uno. Con el contador, el widget sabe cuándo hay un resultado nuevo para mostrar |

Detalles:

- **Cuándo se publica:** en cada cambio de estado (empezar, terminar, resultado, carga de Whisper), cuando aparece o
  desaparece el aviso de «sin audio», y cada 60 s como latido.
- **Si dictado no está corriendo:**
  - al salir, la app borra la clave (`DELETE`);
  - si muere sin avisar, el valor vence solo a los 150 s (`ttl`).

  En los dos casos el botón pasa a «Apagado».
- **Puerto:** se lee de `~/.config/PhoneBox/running-port` en cada envío (si no existe, 8765), así que no se rompe
  si PhoneBox cambia de puerto.
- **Sin bloqueos:** los envíos van en un hilo aparte, con un timeout de 1,5 s. Si se juntan varios, solo sale el
  último. Si PhoneBox está cerrado, se ignora en silencio y queda una sola línea en el log.

Para ver lo que llega:

```bash
curl -s http://127.0.0.1:$(cat ~/.config/PhoneBox/running-port)/api/push/dictado
```

El mismo valor sirve para otros widgets de PhoneBox:

- un **Pushed value** con la clave `dictado`;
- las **reglas** de PhoneBox (por ejemplo, cambiar de página mientras se dicta).

### Configuración

En `~/.config/dictado/config.json`:

| Clave | Por defecto | Qué hace |
|---|---|---|
| `phonebox` | `"auto"` | `"auto"` publica solo si PhoneBox está instalado (existe `~/.config/PhoneBox/running-port`). `true` publica siempre. `false` nunca |

## Cambiar el botón

1. Editá `phonebox/widget.html`. La primera línea, `<!-- widget-dictado -->`, tiene que quedar: es la marca con la
   que el instalador encuentra el widget.
2. Volvé a correr `python3 phonebox/instalar.py`.

Para probarlo en una PC:

1. Abrí el HTML en un navegador, con el `HTML_PRELUDE` de PhoneBox antepuesto. Está en `assets/www/widgets/pc.js`
   del APK.
2. Mandale estados con
   `iframe.contentWindow.postMessage({phonebox: 'data', kind: 'push', value: {dictado: {data: {...}}}}, '*')`.

## Problemas

| Síntoma | Causa y solución |
|---|---|
| El botón dice «Apagado» con dictado corriendo | Dictado se arrancó antes de instalar la integración, o tiene `"phonebox": false`. Reinicialo: `dictado quit && dictado`. Revisá con el `curl` de arriba |
| «Sin resp.» al tocar | El agente no pudo ejecutar el acceso directo. Revisá en *Ajustes › Accesos directos* que la ruta de `dictado` exista (`which dictado`) y volvé a correr el instalador |
| Graba, pero el texto no aparece en la tablet | Es así: el texto queda en el portapapeles de la PC y en `notas/`. La tablet solo muestra «Copiado» |
