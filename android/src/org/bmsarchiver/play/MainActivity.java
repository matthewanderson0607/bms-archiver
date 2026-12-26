package org.bmsarchiver.play;

import android.app.Activity;
import android.os.Bundle;
import android.view.Display;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.util.Collections;

/**
 * Shows play.html from the files in the app, on the whole screen, at the highest refresh rate.
 * No lambdas here: the build uses dx, which cannot turn them into code that Android runs.
 */
public class MainActivity extends Activity {
    static final String HOST = "app.invalid"; // never a real address
    WebView web;
    volatile float rate;

    private final Runnable readRate = new Runnable() {
        @Override
        public void run() {
            rate = getWindowManager().getDefaultDisplay().getRefreshRate();
            web.postDelayed(this, 1000);
        }
    };

    /** What the page can ask the app. */
    public class Bridge {
        @JavascriptInterface
        public float screenRate() {
            return rate;
        }
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        web = new WebView(this);
        web.setBackgroundColor(0xff0e0f13);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true); // the settings of the game
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setTextZoom(100);
        web.addJavascriptInterface(new Bridge(), "AndroidApp");
        web.setWebViewClient(new Files());
        setContentView(web);
        web.loadUrl("https://" + HOST + "/play.html");
    }

    /** Ask for the fastest mode that keeps the resolution. The system may refuse, as when saving power. */
    private void askForFastScreen() {
        Display display = getWindowManager().getDefaultDisplay();
        Display.Mode best = display.getMode();
        for (Display.Mode mode : display.getSupportedModes()) {
            if (mode.getPhysicalWidth() == best.getPhysicalWidth()
                    && mode.getPhysicalHeight() == best.getPhysicalHeight()
                    && mode.getRefreshRate() > best.getRefreshRate()) {
                best = mode;
            }
        }
        WindowManager.LayoutParams window = getWindow().getAttributes();
        window.preferredDisplayModeId = best.getModeId();
        getWindow().setAttributes(window);
        try { // from Android 15 each view also has a rate; -4 is REQUESTED_FRAME_RATE_CATEGORY_HIGH
            View.class.getMethod("setRequestedFrameRate", float.class).invoke(web, -4f);
        } catch (ReflectiveOperationException older) {
            // not needed there
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        askForFastScreen();
        web.removeCallbacks(readRate);
        readRate.run();
    }

    @Override
    protected void onPause() {
        web.evaluateJavascript("pause()", null);
        web.removeCallbacks(readRate);
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        }
    }

    /** Back pauses a song or closes a screen first, and leaves the app from the list of charts. */
    @Override
    public void onBackPressed() {
        web.evaluateJavascript("goBack()", new ValueCallback<String>() {
            @Override
            public void onReceiveValue(String handled) {
                if (!"true".equals(handled)) finish();
            }
        });
    }

    /** Answers every request from the files in the app; nothing goes to the network. */
    class Files extends WebViewClient {
        // Overrides a method of Android 7, which the API 23 used by the build does not know.
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            return !HOST.equals(request.getUrl().getHost());
        }

        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            if ("data".equals(request.getUrl().getScheme())) return null;
            String path = request.getUrl().getPath();
            if (HOST.equals(request.getUrl().getHost()) && path != null && path.length() > 1) {
                try {
                    String type = type(path);
                    return new WebResourceResponse(type, type.startsWith("text/") ? "utf-8" : null,
                            getAssets().open(path.substring(1)));
                } catch (IOException missing) {
                    // answered below
                }
            }
            return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found",
                    Collections.<String, String>emptyMap(), new ByteArrayInputStream(new byte[0]));
        }

        private String type(String path) {
            if (path.endsWith(".html")) return "text/html";
            if (path.endsWith(".js")) return "text/javascript";
            if (path.endsWith(".css")) return "text/css";
            if (path.endsWith(".json")) return "application/json";
            if (path.endsWith(".woff2")) return "font/woff2";
            return path.endsWith(".mp3") ? "audio/mpeg" : "application/octet-stream";
        }
    }
}
