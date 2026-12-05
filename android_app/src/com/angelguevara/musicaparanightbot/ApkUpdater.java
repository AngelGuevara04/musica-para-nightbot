package com.angelguevara.musicaparanightbot;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Checks GitHub Releases for newer MusicaParaNightbot.apk versions, downloads
 * them with live progress callbacks, and invokes Android's native PackageInstaller.
 */
public class ApkUpdater {
    public static final String CURRENT_VERSION = "1.7.0";
    private static final String LATEST_API =
            "https://api.github.com/repos/AngelGuevara04/musica-para-nightbot/releases/latest";

    public interface CheckCallback {
        void onResult(JSONObject result);
    }

    public interface ProgressCallback {
        void onProgress(int percent, String status);
        void onError(String message);
        void onReadyToInstall();
    }

    public static int[] parseVersion(String raw) {
        String clean = raw == null ? "0.0.0" : raw.trim().replaceFirst("^[vV]", "");
        String[] parts = clean.split("\\.");
        int[] nums = new int[]{0, 0, 0};
        for (int i = 0; i < Math.min(3, parts.length); i++) {
            try {
                nums[i] = Integer.parseInt(parts[i].replaceAll("[^0-9]", ""));
            } catch (Exception ignored) {
            }
        }
        return nums;
    }

    public static boolean isNewer(String remote, String local) {
        int[] r = parseVersion(remote);
        int[] l = parseVersion(local);
        for (int i = 0; i < 3; i++) {
            if (r[i] != l[i]) return r[i] > l[i];
        }
        return false;
    }

    public static void checkLatestAsync(CheckCallback cb) {
        new Thread(() -> {
            JSONObject out = new JSONObject();
            try {
                HttpURLConnection conn = (HttpURLConnection) new URL(LATEST_API).openConnection();
                conn.setRequestMethod("GET");
                conn.setRequestProperty("Accept", "application/vnd.github+json");
                conn.setRequestProperty("User-Agent", "MusicaParaNightbot-Android/" + CURRENT_VERSION);
                conn.setConnectTimeout(10000);
                conn.setReadTimeout(10000);

                int code = conn.getResponseCode();
                if (code != 200) {
                    out.put("ok", false);
                    out.put("error", "GitHub HTTP " + code);
                    cb.onResult(out);
                    return;
                }

                StringBuilder sb = new StringBuilder();
                try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream()))) {
                    String line;
                    while ((line = br.readLine()) != null) sb.append(line);
                }

                JSONObject rel = new JSONObject(sb.toString());
                String tag = rel.optString("tag_name", "").replaceFirst("^[vV]", "");
                String notes = rel.optString("body", "");
                String apkUrl = "";
                JSONArray assets = rel.optJSONArray("assets");
                if (assets != null) {
                    for (int i = 0; i < assets.length(); i++) {
                        JSONObject a = assets.getJSONObject(i);
                        String name = a.optString("name", "");
                        if (name.toLowerCase().endsWith(".apk")) {
                            apkUrl = a.optString("browser_download_url", "");
                            break;
                        }
                    }
                }

                boolean hasUpdate = !tag.isEmpty() && !apkUrl.isEmpty() && isNewer(tag, CURRENT_VERSION);
                out.put("ok", true);
                out.put("current", CURRENT_VERSION);
                out.put("latest", tag);
                out.put("hasUpdate", hasUpdate);
                out.put("apkUrl", apkUrl);
                out.put("notes", notes);
            } catch (Exception e) {
                try {
                    out.put("ok", false);
                    out.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            cb.onResult(out);
        }).start();
    }

    public static void downloadAndInstallAsync(Context ctx, String apkUrl, ProgressCallback cb) {
        new Thread(() -> {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !ctx.getPackageManager().canRequestPackageInstalls()) {
                    cb.onProgress(0, "Activa 'Instalar apps desconocidas' para Nightbot Mod...");
                    Intent perm = new Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + ctx.getPackageName())
                    );
                    perm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    ctx.startActivity(perm);
                    cb.onError("Activa el permiso 'Permitir desde esta fuente' y vuelve a tocar Actualizar.");
                    return;
                }

                cb.onProgress(5, "Descargando actualización desde GitHub...");
                HttpURLConnection conn = (HttpURLConnection) new URL(apkUrl).openConnection();
                conn.setInstanceFollowRedirects(true);
                conn.setRequestProperty("User-Agent", "MusicaParaNightbot-Android/" + CURRENT_VERSION);
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(30000);

                int code = conn.getResponseCode();
                if (code != 200) {
                    cb.onError("Error descargando APK (HTTP " + code + ")");
                    return;
                }

                int total = conn.getContentLength();
                File dir = new File(ctx.getFilesDir(), "updates");
                if (!dir.exists()) dir.mkdirs();
                File outFile = new File(dir, "update.apk");

                try (InputStream in = conn.getInputStream();
                     FileOutputStream fos = new FileOutputStream(outFile)) {
                    byte[] buf = new byte[16384];
                    long done = 0;
                    int lastPct = 5;
                    int read;
                    while ((read = in.read(buf)) != -1) {
                        fos.write(buf, 0, read);
                        done += read;
                        if (total > 0) {
                            int pct = (int) Math.min(99, (done * 100L) / total);
                            if (pct >= lastPct + 5) {
                                lastPct = pct;
                                cb.onProgress(pct, "Descargando... " + pct + "%");
                            }
                        }
                    }
                    fos.flush();
                }

                cb.onProgress(100, "Abriendo instalador de Android...");
                Intent install = new Intent(Intent.ACTION_VIEW);
                install.setDataAndType(ApkFileProvider.UPDATE_APK_URI, "application/vnd.android.package-archive");
                install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                ctx.startActivity(install);
                cb.onReadyToInstall();
            } catch (Exception e) {
                cb.onError("Error actualizando: " + e.getMessage());
            }
        }).start();
    }
}
