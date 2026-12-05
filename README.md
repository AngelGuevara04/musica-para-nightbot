# 🎵 Música para Nightbot

App de escritorio ligera para Windows que automatiza pedidos de canciones en Twitch (`!songs request <enlace_youtube>`) sincronizada en tiempo real con la cola pública de **Nightbot**.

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
