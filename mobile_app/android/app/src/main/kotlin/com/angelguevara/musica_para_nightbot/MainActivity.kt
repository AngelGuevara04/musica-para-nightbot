package com.angelguevara.musica_para_nightbot

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    companion object {
        private const val CHANNEL = "com.angelguevara.musicaparanightbot/native"
        private const val REQ_NOTIF = 301
    }

    private var methodChannel: MethodChannel? = null
    private var pendingSetupB64: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingSetupB64 = extractSetup(intent)
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF)
        }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val ch = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL)
        methodChannel = ch
        ch.setMethodCallHandler { call, result ->
            when (call.method) {
                "consumePendingSetup" -> {
                    val v = pendingSetupB64
                    pendingSetupB64 = null
                    result.success(v)
                }
                "isKeepAliveActive" -> result.success(KeepAliveService.isRunning)
                "setKeepAlive" -> {
                    val enabled = call.argument<Boolean>("enabled") ?: false
                    val status = call.argument<String>("status") ?: "Auto-DJ y Moderador activos"
                    if (enabled) {
                        KeepAliveService.start(this, status)
                    } else {
                        KeepAliveService.stop(this)
                    }
                    result.success(true)
                }
                "downloadAndInstallApk" -> {
                    val url = call.argument<String>("url") ?: ""
                    if (url.isEmpty()) {
                        result.error("NO_URL", "URL de APK vacía", null)
                        return@setMethodCallHandler
                    }
                    result.success(true)
                    ApkUpdater.downloadAndInstall(
                        this,
                        url,
                        onProgress = { pct, msg ->
                            runOnUiThread {
                                methodChannel?.invokeMethod("onUpdateProgress", mapOf("percent" to pct, "status" to msg))
                            }
                        },
                        onError = { err ->
                            runOnUiThread {
                                methodChannel?.invokeMethod("onUpdateError", mapOf("error" to err))
                            }
                        },
                        onDone = {
                            runOnUiThread {
                                methodChannel?.invokeMethod("onUpdateDone", null)
                            }
                        },
                    )
                }
                else -> result.notImplemented()
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val setup = extractSetup(intent)
        if (!setup.isNullOrEmpty()) {
            if (methodChannel != null) {
                runOnUiThread { methodChannel?.invokeMethod("onSetupDeepLink", setup) }
            } else {
                pendingSetupB64 = setup
            }
        }
    }

    private fun extractSetup(intent: Intent?): String? {
        val data = intent?.data ?: return null
        if (data.scheme == "nightbotmod") {
            val d = data.getQueryParameter("d")
            if (!d.isNullOrEmpty()) return d
        }
        val frag = data.fragment
        if (frag != null && frag.startsWith("setup=")) {
            return frag.substring(6)
        }
        return null
    }
}
