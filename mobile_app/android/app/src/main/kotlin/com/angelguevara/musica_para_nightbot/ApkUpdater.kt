package com.angelguevara.musica_para_nightbot

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

object ApkUpdater {
    fun downloadAndInstall(
        ctx: Context,
        apkUrl: String,
        onProgress: (Int, String) -> Unit,
        onError: (String) -> Unit,
        onDone: () -> Unit,
    ) {
        Thread {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !ctx.packageManager.canRequestPackageInstalls()) {
                    onProgress(0, "Activa 'Instalar apps desconocidas' para Nightbot Mod...")
                    val perm = Intent(
                        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:${ctx.packageName}"),
                    ).apply {
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    ctx.startActivity(perm)
                    onError("Activa 'Permitir desde esta fuente' y vuelve a pulsar Actualizar.")
                    return@Thread
                }

                onProgress(5, "Descargando actualización desde GitHub...")
                val conn = (URL(apkUrl).openConnection() as HttpURLConnection).apply {
                    instanceFollowRedirects = true
                    setRequestProperty("User-Agent", "MusicaParaNightbot-Android/2.1.0")
                    connectTimeout = 15000
                    readTimeout = 45000
                }
                val code = conn.responseCode
                if (code != 200) {
                    onError("Error descargando APK (HTTP $code)")
                    return@Thread
                }

                val total = conn.contentLengthLong
                val dir = File(ctx.filesDir, "updates").apply { if (!exists()) mkdirs() }
                val outFile = File(dir, "update.apk")

                conn.inputStream.use { input ->
                    FileOutputStream(outFile).use { fos ->
                        val buf = ByteArray(16384)
                        var done = 0L
                        var lastPct = 5
                        while (true) {
                            val read = input.read(buf)
                            if (read == -1) break
                            fos.write(buf, 0, read)
                            done += read
                            if (total > 0) {
                                val pct = ((done * 100L) / total).toInt().coerceIn(5, 99)
                                if (pct >= lastPct + 3) {
                                    lastPct = pct
                                    onProgress(pct, "Descargando... $pct%")
                                }
                            }
                        }
                        fos.flush()
                    }
                }

                onProgress(100, "Abriendo instalador de Android...")
                val install = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(ApkFileProvider.UPDATE_APK_URI, "application/vnd.android.package-archive")
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                ctx.startActivity(install)
                onDone()
            } catch (e: Exception) {
                onError("Error actualizando: ${e.message}")
            }
        }.start()
    }
}
