package com.angelguevara.musicaparanightbot;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.JsResult;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import org.json.JSONObject;

public class MainActivity extends Activity {
    private static final String APP_BASE_URL = "https://angelguevara04.github.io/musica-para-nightbot/";
    private static final int REQ_CAMERA = 201;
    private static final int REQ_NOTIF = 202;

    private FrameLayout rootLayout;
    private WebView webView;
    private View customVideoView;
    private WebChromeClient.CustomViewCallback customViewCallback;
    private PermissionRequest pendingWebPermission;
    private boolean pageLoaded = false;
    private String pendingSetupB64 = null;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(Color.parseColor("#0E0E14"));
        setContentView(rootLayout);

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#0E0E14"));
        rootLayout.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new AndroidBridge(), "AndroidApp");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String host = uri.getHost() != null ? uri.getHost().toLowerCase() : "";
                if (host.equals("angelguevara04.github.io")
                        || host.endsWith(".twitch.tv")
                        || host.equals("twitch.tv")) {
                    return false;
                }
                if ("nightbotmod".equals(uri.getScheme())) {
                    handleIncomingIntent(new Intent(Intent.ACTION_VIEW, uri));
                    return true;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                pageLoaded = true;
                if (pendingSetupB64 != null) {
                    String b64 = pendingSetupB64;
                    pendingSetupB64 = null;
                    deliverSetupToJs(b64);
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                runOnUiThread(() -> {
                    boolean needsCam = false;
                    for (String r : request.getResources()) {
                        if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r)) {
                            needsCam = true;
                            break;
                        }
                    }
                    if (needsCam && checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                        pendingWebPermission = request;
                        requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
                    } else {
                        request.grant(request.getResources());
                    }
                });
            }

            @Override
            public void onShowCustomView(View view, CustomViewCallback callback) {
                if (customVideoView != null) {
                    callback.onCustomViewHidden();
                    return;
                }
                customVideoView = view;
                customViewCallback = callback;
                rootLayout.addView(view, new FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT
                ));
                getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
            }

            @Override
            public void onHideCustomView() {
                if (customVideoView == null) return;
                rootLayout.removeView(customVideoView);
                customVideoView = null;
                if (customViewCallback != null) {
                    customViewCallback.onCustomViewHidden();
                    customViewCallback = null;
                }
                getWindow().clearFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
            }

            @Override
            public boolean onJsConfirm(WebView view, String url, String message, JsResult result) {
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("Confirmar")
                        .setMessage(message)
                        .setPositiveButton("Sí", (d, w) -> result.confirm())
                        .setNegativeButton("Cancelar", (d, w) -> result.cancel())
                        .setOnCancelListener(d -> result.cancel())
                        .show();
                return true;
            }
        });

        // Request notification permission once on Android 13+ for Foreground Service
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF);
        }

        String initialUrl = APP_BASE_URL + "?native=1&v=" + ApkUpdater.CURRENT_VERSION;
        String setup = extractSetupFromIntent(getIntent());
        if (setup != null && !setup.isEmpty()) {
            initialUrl += "#setup=" + setup;
        }
        webView.loadUrl(initialUrl);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingIntent(intent);
    }

    private void handleIncomingIntent(Intent intent) {
        String setup = extractSetupFromIntent(intent);
        if (setup == null || setup.isEmpty()) return;
        if (pageLoaded) {
            deliverSetupToJs(setup);
        } else {
            pendingSetupB64 = setup;
        }
    }

    private String extractSetupFromIntent(Intent intent) {
        if (intent == null) return null;
        Uri data = intent.getData();
        if (data == null) return null;
        if ("nightbotmod".equals(data.getScheme())) {
            String d = data.getQueryParameter("d");
            if (d != null && !d.isEmpty()) return d;
        }
        String frag = data.getFragment();
        if (frag != null && frag.startsWith("setup=")) {
            return frag.substring(6);
        }
        return null;
    }

    private void deliverSetupToJs(String b64) {
        String safe = b64.replace("\\", "\\\\").replace("'", "\\'");
        evalJs("window.__importSetupFromNative && window.__importSetupFromNative('" + safe + "');");
    }

    private void evalJs(String script) {
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(script, null);
            }
        });
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_CAMERA) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (pendingWebPermission != null) {
                if (granted) {
                    pendingWebPermission.grant(pendingWebPermission.getResources());
                } else {
                    pendingWebPermission.deny();
                }
                pendingWebPermission = null;
            }
            evalJs("window.__onCameraPermission && window.__onCameraPermission(" + (granted ? "true" : "false") + ");");
        }
    }

    @Override
    public void onBackPressed() {
        if (customVideoView != null) {
            webView.getWebChromeClient();
            rootLayout.removeView(customVideoView);
            customVideoView = null;
            if (customViewCallback != null) {
                customViewCallback.onCustomViewHidden();
                customViewCallback = null;
            }
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
            return;
        }
        // Minimize instead of killing so Auto-DJ stays alive in background
        moveTaskToBack(true);
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
    }

    private class AndroidBridge {
        @JavascriptInterface
        public String getVersion() {
            return ApkUpdater.CURRENT_VERSION;
        }

        @JavascriptInterface
        public boolean isKeepAliveActive() {
            return KeepAliveService.isRunning();
        }

        @JavascriptInterface
        public void setKeepAlive(boolean enabled, String statusText) {
            runOnUiThread(() -> {
                if (enabled) {
                    KeepAliveService.start(MainActivity.this, statusText);
                } else {
                    KeepAliveService.stop(MainActivity.this);
                }
            });
        }

        @JavascriptInterface
        public void requestCameraPermission() {
            runOnUiThread(() -> {
                if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                    evalJs("window.__onCameraPermission && window.__onCameraPermission(true);");
                } else {
                    requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
                }
            });
        }

        @JavascriptInterface
        public void checkForUpdate() {
            ApkUpdater.checkLatestAsync(result -> {
                String json = JSONObject.quote(result.toString());
                evalJs("window.__onApkUpdateInfo && window.__onApkUpdateInfo(JSON.parse(" + json + "));");
            });
        }

        @JavascriptInterface
        public void downloadAndInstallUpdate(String apkUrl) {
            ApkUpdater.downloadAndInstallAsync(MainActivity.this, apkUrl, new ApkUpdater.ProgressCallback() {
                @Override
                public void onProgress(int percent, String status) {
                    evalJs("window.__onApkUpdateProgress && window.__onApkUpdateProgress("
                            + percent + "," + JSONObject.quote(status) + ");");
                }

                @Override
                public void onError(String message) {
                    evalJs("window.__onApkUpdateError && window.__onApkUpdateError("
                            + JSONObject.quote(message) + ");");
                }

                @Override
                public void onReadyToInstall() {
                    evalJs("window.__onApkUpdateDone && window.__onApkUpdateDone();");
                }
            });
        }

        @JavascriptInterface
        public void openExternalUrl(String url) {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (Exception ignored) {
            }
        }
    }
}
