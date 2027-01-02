# 🎛️ StreamMod (Windows + Android)

Centro de control ligero para **Windows (`.exe`)** y **Android nativo (`.apk`)** para **moderar Twitch**, gestionar tu **stream en vivo** (título, juego con autocompletado oficial, modos del chat, Escudo, chat y video en vivo) y automatizar la música de **Nightbot** (Auto-DJ y cada 2 canciones).

## ⬇️ Descarga directa desde GitHub

- **📱 App Móvil Android (`.apk` nativa):** [Ir al último Release en GitHub (toca `MusicaParaNightbot.apk` en Assets)](https://github.com/AngelGuevara04/musica-para-nightbot/releases/latest)
- **💻 App de Escritorio Windows (`.exe`):** [Descargar MusicaParaNightbot.exe (última versión)](https://github.com/AngelGuevara04/musica-para-nightbot/releases/latest/download/MusicaParaNightbot.exe)

*(Ambas versiones buscan e instalan actualizaciones automáticamente desde GitHub Releases).*

### 📱 Cómo pasar tus tokens y permisos de Moderador al celular en 1 segundo
1. Instala `MusicaParaNightbot.apk` en tu Android (puedes bajarlo con el enlace de arriba o escaneando el **QR 1** en la pestaña `📱 Móvil` de tu PC).
2. En tu PC abre **`📱 Móvil`** → pulsa **`👁️ Mostrar QR de configuración`** (privado, no lo muestres en stream).
3. En tu celular abre la app → **`⚙️ Config`** → **`📷 Escanear QR de mi PC`** y apunta al código QR.
   - Se importan al instante tu canal, usuario, token OAuth con permisos de Moderador, Auto-DJ, cada 2 canciones y tiempos — funcionando incluso con tu PC apagada y en segundo plano.

## Funciones principales

- **Dos modos dinámicos + Modo Moderador**:
  - **💬 Modo espectador / amigo**: pide canciones por el chat de Twitch (`!songs request <enlace>`).
  - **🛡️ Modo Moderador (auto-detectado en Twitch)**: desbloquea botones de **Play, Pausa, Saltar, Guardar a playlist, Volumen (0–100%), Subir al #1 (`!songs promote`) y Borrar (`!songs delete`)** directo sobre la cola de Nightbot.
  - **👑 Modo dueño del stream (100% silencioso)**: inicia sesión directo con Nightbot y agrega/controla canciones directo al reproductor **sin escribir ningún mensaje en el chat**.
- **Cola unificada en vivo**: muestra arriba lo que está sonando en Nightbot + las canciones ya programadas en el stream, y debajo tus canciones por enviar (o la 1 sugerencia de Auto-DJ).
- **Búsqueda inteligente + vista previa de audio + filtro anti-conciertos**: busca por nombre, artista, fragmento de letra o enlace/playlist de YouTube; escucha una **vista previa integrada** (con pausa, salto directo al coro y volumen) antes de agregar a la cola; evita versiones en vivo/conciertos con tiempos muertos y prioriza grabaciones de estudio.
- **Recomendaciones y Auto-DJ sincronizado**:
  - Usa el Mix/Radio automático de YouTube basado en lo que suena en el stream.
  - Auto-DJ **solo se activa cuando Nightbot llega a 0 canciones en espera**, respeta una ventana de **10 segundos de prioridad** para tus canciones y prepara únicamente **1 sugerencia** para que nunca pare la música.
- **Auto-actualización integrada**: la versión `.exe` busca nuevas versiones en **GitHub Releases** y se actualiza sola con un clic sin tener que volver a pasar el archivo a otras PCs.
- **Bajo consumo**: importación diferida de `yt-dlp`, caché de búsquedas, sondeo adaptativo y registro de actividad minimizado por defecto.

## Descarga e instalación (Windows)

1. Descarga `MusicaParaNightbot.exe` desde la sección **Releases** de este repositorio.
2. Ábrelo con doble clic (no requiere instalar Python).
3. Ve a **⚙️ Configuración**, pon el canal de Twitch, tu usuario y tu token OAuth (`chat:read` y `chat:edit` desde https://twitchtokengenerator.com/) y guarda.

> Tus credenciales se guardan únicamente en tu PC (`%APPDATA%\MusicaParaNightbot\config.json`) y nunca se comparten al copiar el `.exe`.

## Ejecutar o compilar desde código fuente

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Para compilar una nueva versión `.exe`:
1. Sube `APP_VERSION` en `updater.py`.
2. Ejecuta `compilar_exe.bat` (genera `dist\MusicaParaNightbot.exe`).
3. Crea un nuevo Release en GitHub adjuntando `MusicaParaNightbot.exe` — todas las PCs con el `.exe` detectarán la actualización automáticamente.
