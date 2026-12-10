package org.sanguosha.tavern;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Gravity;
import android.view.WindowInsets;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.util.Collections;

public final class MainActivity extends Activity {
    private static final int HTTP = BuildConfig.HTTP_PORT;
    private static final int WS = HTTP + 1;
    private static final String ORIGIN = "http://127.0.0.1:" + HTTP;
    private static final int CHOOSE_FILE = 100;
    private static final int STARTING = 1, RUNNING = 2, FAILED = 3;
    private static volatile int runtimeState = 0;

    private final Handler mainThread = new Handler(Looper.getMainLooper());
    private final Runnable poll = this::pollRuntime;
    private FrameLayout container;
    private TextView status;
    private WebView web;
    private ValueCallback<Uri[]> fileCallback;

    public static final class ReadySignal {
        public void run() {
            runtimeState = RUNNING;
            Log.i("SanguoshaRuntime", "HTTP and WebSocket ready");
        }
    }

    private static synchronized void startRuntime(Context context) {
        if (runtimeState != 0) return;
        runtimeState = STARTING;
        Context app = context.getApplicationContext();
        Thread worker = new Thread(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(app));
                File dataRoot = new File(app.getFilesDir(), "sanguosha");
                Python.getInstance().getModule("android_runtime")
                        .callAttr("run", dataRoot.getAbsolutePath(), HTTP, WS, new ReadySignal());
            } catch (RuntimeException failure) {
                Log.e("SanguoshaRuntime", "Local engine failed", failure);
            } finally {
                runtimeState = FAILED;
            }
        }, "sanguosha-python");
        worker.setDaemon(true);
        worker.start();
    }

    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        container = new FrameLayout(this);
        container.setBackgroundColor(Color.rgb(23, 20, 16));
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            container.setOnApplyWindowInsetsListener((view, insets) -> {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }
        status = new TextView(this);
        status.setGravity(Gravity.CENTER);
        status.setTextColor(Color.rgb(232, 205, 162));
        status.setTextSize(17);
        status.setText("正在启动本地牌桌…");
        container.addView(status, new FrameLayout.LayoutParams(-1, -1));
        setContentView(container);
        startRuntime(this);
        mainThread.post(poll);
    }

    private void pollRuntime() {
        if (runtimeState == RUNNING && web == null) openTable();
        if (runtimeState == FAILED) {
            if (web != null) {
                container.removeView(web);
                web.destroy();
                web = null;
                container.addView(status, new FrameLayout.LayoutParams(-1, -1));
            }
            status.setText("本地牌桌启动失败。请从系统设置强制停止后重开。");
            return;
        }
        mainThread.postDelayed(poll, web == null ? 200 : 1000);
    }

    private static boolean isLocal(Uri uri) {
        return "http".equals(uri.getScheme()) && "127.0.0.1".equals(uri.getHost())
                && uri.getPort() == HTTP && uri.getUserInfo() == null;
    }

    private void openTable() {
        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(23, 20, 16));
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true); // System picker grants the chosen content URI.
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !isLocal(request.getUrl());
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                if (isLocal(request.getUrl()) || (!request.isForMainFrame()
                        && request.getUrl().toString().startsWith("data:image/"))) return null;
                return new WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden",
                        Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                    FileChooserParams parameters) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                try {
                    startActivityForResult(parameters.createIntent(), CHOOSE_FILE);
                } catch (ActivityNotFoundException failure) {
                    fileCallback = null;
                    callback.onReceiveValue(null);
                }
                return true;
            }
        });
        container.removeView(status);
        container.addView(web, new FrameLayout.LayoutParams(-1, -1));
        web.loadUrl(ORIGIN + "/");
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != CHOOSE_FILE || fileCallback == null) return;
        ValueCallback<Uri[]> callback = fileCallback;
        fileCallback = null;
        Uri[] chosen = WebChromeClient.FileChooserParams.parseResult(resultCode, data);
        if (chosen != null) {
            for (Uri uri : chosen) {
                if (uri == null || !"content".equals(uri.getScheme())) {
                    callback.onReceiveValue(null);
                    return;
                }
            }
        }
        callback.onReceiveValue(chosen);
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override protected void onDestroy() {
        mainThread.removeCallbacks(poll);
        if (fileCallback != null) fileCallback.onReceiveValue(null);
        fileCallback = null;
        if (web != null) {
            container.removeView(web);
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
