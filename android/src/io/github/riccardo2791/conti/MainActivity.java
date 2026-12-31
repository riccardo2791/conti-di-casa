package io.github.riccardo2791.conti;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ComponentName;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.HttpAuthHandler;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** A window on the page served by the server. If the server cannot be reached it offers to turn Tailscale on. */
public class MainActivity extends Activity {
    private static final String TAILSCALE = "com.tailscale.ipn";
    private static final int PICK_FILE = 1;
    private enum Answer { OK, OTHER, NONE }

    private final ExecutorService worker = Executors.newCachedThreadPool();
    private SharedPreferences prefs;
    private WebView web;
    private View gate, busy;
    private TextView title, text;
    private EditText address;
    private Button first, second, third, fourth;
    private ValueCallback<Uri[]> chooser;
    private String loaded;          // address shown in the page, null until it has been opened
    private boolean offline;        // the user chose to go on without the server
    private long left;              // when the app was last left
    private int round;              // every check has a number: late answers of older checks are ignored

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        prefs = getPreferences(MODE_PRIVATE);
        web = findViewById(R.id.web);
        gate = findViewById(R.id.gate);
        busy = findViewById(R.id.busy);
        title = findViewById(R.id.title);
        text = findViewById(R.id.text);
        address = findViewById(R.id.address);
        first = findViewById(R.id.first);
        second = findViewById(R.id.second);
        third = findViewById(R.id.third);
        fourth = findViewById(R.id.fourth);
        address.setOnEditorActionListener((v, action, key) -> {
            if (action == EditorInfo.IME_ACTION_GO || key != null) { saveAddress(); return true; }
            return false;
        });
        setUpWeb();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (System.currentTimeMillis() - left > 5 * 60_000) offline = false;      // after a while, offer Tailscale again
        if (server() == null) askAddress();
        else if (address.getVisibility() != View.VISIBLE) check(0);
    }

    @Override
    protected void onStop() {
        super.onStop();
        left = System.currentTimeMillis();
    }

    @Override
    protected void onDestroy() {
        worker.shutdownNow();
        web.destroy();
        super.onDestroy();
    }

    private String server() { return prefs.getString("server", null); }

    // ---------------------------------------------------------------- reaching the server

    /** Asks the server for a sign of life; keeps trying for the given seconds before giving up. */
    private void check(int seconds) {
        final int mine = ++round;
        final String server = server();
        final long until = System.currentTimeMillis() + seconds * 1000L;
        if (loaded == null || gate.getVisibility() == View.VISIBLE)
            show(seconds > 0 ? R.string.turning_on : R.string.connecting, 0, true);
        worker.execute(() -> {
            Answer a = probe(server);
            while (a != Answer.OK && System.currentTimeMillis() < until && mine == round) {
                try { Thread.sleep(1000); } catch (InterruptedException e) { return; }
                a = probe(server);
            }
            final Answer answer = a;
            runOnUiThread(() -> {
                if (mine != round || isDestroyed()) return;
                if (answer == Answer.OK) open(server);
                else if (!offline) explain(answer, seconds > 0);
            });
        });
    }

    private static Answer probe(String server) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(server + "/healthz").openConnection();
            c.setConnectTimeout(4000);
            c.setReadTimeout(4000);
            c.setInstanceFollowRedirects(false);
            if (c.getResponseCode() != 200) return Answer.OTHER;
            byte[] b = new byte[64];
            int n = c.getInputStream().read(b);
            return n > 0 && new String(b, 0, n, "UTF-8").contains("\"ok\"") ? Answer.OK : Answer.OTHER;
        } catch (Exception e) {
            return Answer.NONE;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private void open(String server) {
        boolean back = server.equals(loaded) && (offline || gate.getVisibility() == View.VISIBLE);
        offline = false;
        prefs.edit().putString("seen", server).apply();
        showPage(server);
        if (back) web.evaluateJavascript("typeof load==='function'&&void load()", null);      // sends what was written offline
    }

    /** The page keeps a copy of itself, but only on a secure address: https, or the phone itself. */
    private boolean canWorkOffline() {
        String s = server();
        return s != null && s.equals(prefs.getString("seen", null)) && (s.startsWith("https://") || s.matches("http://(localhost|127\\.0\\.0\\.1)(:\\d+)?"));
    }

    private void workOffline() {
        round++;
        offline = true;
        showPage(server());
    }

    private void showPage(String server) {
        gate.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        if (!server.equals(loaded)) {
            loaded = server;
            web.loadUrl(server + "/");
        }
    }

    private void explain(Answer answer, boolean tried) {
        boolean installed = getPackageManager().getLaunchIntentForPackage(TAILSCALE) != null;
        if (answer == Answer.OTHER) {
            show(R.string.other_title, R.string.other_text, false);
            button(first, R.string.change_address, v -> askAddress());
            button(second, R.string.try_again, v -> check(0));
        } else if (installed && !vpnActive()) {
            show(R.string.off_title, tried ? R.string.off_failed : R.string.off_text, false);
            if (tried) button(first, R.string.open_tailscale, v -> openTailscale());
            else button(first, R.string.turn_on, v -> turnOn());
            button(third, R.string.try_again, v -> check(0));
            button(fourth, R.string.change_address, v -> askAddress());
        } else if (!installed && needsTailscale()) {
            show(R.string.missing_title, R.string.missing_text, false);
            button(first, R.string.install, v -> startOrToast(new Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=" + TAILSCALE))));
            button(third, R.string.try_again, v -> check(0));
            button(fourth, R.string.change_address, v -> askAddress());
        } else {
            show(R.string.silent_title, R.string.silent_text, false);
            button(first, R.string.try_again, v -> check(0));
            if (installed) button(third, R.string.open_tailscale, v -> openTailscale());
            button(fourth, R.string.change_address, v -> askAddress());
        }
        if (answer == Answer.NONE && canWorkOffline()) button(second, R.string.work_offline, v -> workOffline());
    }

    private boolean needsTailscale() {
        String host = Uri.parse(server()).getHost();
        return host != null && (host.endsWith(".ts.net") || host.matches("100\\.(6[4-9]|[7-9]\\d|1[01]\\d|12[0-7])\\..*"));
    }

    private boolean vpnActive() {
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        for (Network n : cm.getAllNetworks()) {
            NetworkCapabilities c = cm.getNetworkCapabilities(n);
            if (c != null && c.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return true;
        }
        return false;
    }

    /** Tailscale listens for this request from other apps. If it does not react, the next screen opens the app itself. */
    private void turnOn() {
        sendBroadcast(new Intent(TAILSCALE + ".CONNECT_VPN")
                .setComponent(new ComponentName(TAILSCALE, TAILSCALE + ".IPNReceiver"))
                .addFlags(Intent.FLAG_RECEIVER_FOREGROUND | Intent.FLAG_INCLUDE_STOPPED_PACKAGES));
        check(15);
    }

    private void openTailscale() { startOrToast(getPackageManager().getLaunchIntentForPackage(TAILSCALE)); }

    private void startOrToast(Intent i) {
        try { startActivity(i); } catch (Exception e) { toast(getString(R.string.cannot_open)); }
    }

    // ---------------------------------------------------------------- the screen shown when there is no page

    private void show(int head, int body, boolean working) {
        gate.setVisibility(View.VISIBLE);
        web.setVisibility(View.INVISIBLE);
        title.setText(head);
        text.setVisibility(body == 0 ? View.GONE : View.VISIBLE);
        if (body != 0) text.setText(body);
        busy.setVisibility(working ? View.VISIBLE : View.GONE);
        for (View v : new View[]{address, first, second, third, fourth}) v.setVisibility(View.GONE);
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(gate.getWindowToken(), 0);
    }

    private void button(Button b, int label, View.OnClickListener action) {
        b.setText(label);
        b.setOnClickListener(action);
        b.setVisibility(View.VISIBLE);
    }

    private void askAddress() {
        round++;
        show(R.string.address_title, R.string.address_text, false);
        address.setVisibility(View.VISIBLE);
        if (server() != null) {
            address.setText(server());
            button(second, R.string.cancel, v -> check(0));
        }
        button(first, R.string.connect, v -> saveAddress());
        address.requestFocus();
    }

    private void saveAddress() {
        String s = address.getText().toString().trim().replaceAll("/+$", "");
        if (!s.contains("://")) s = (s.matches("(?i).*\\.ts\\.net(:\\d+)?") ? "https://" : "http://") + s;
        if (!s.matches("(?i)https?://[^/\\s:@]+(:\\d+)?") && !s.matches("(?i)https?://\\[[0-9a-f:]+\\](:\\d+)?")) {
            toast(getString(R.string.bad_address));
            return;
        }
        prefs.edit().putString("server", s).apply();
        check(0);
    }

    private void toast(String s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }

    // ---------------------------------------------------------------- the page

    private boolean sameServer(Uri u) {
        Uri s = Uri.parse(loaded == null ? "" : loaded);
        return u != null && s.getAuthority() != null && s.getAuthority().equalsIgnoreCase(u.getAuthority()) && s.getScheme().equalsIgnoreCase(u.getScheme());
    }

    private void setUpWeb() {
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " ContiDiCasa/1.1");
        web.setBackgroundColor(getColor(R.color.page));
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (sameServer(r.getUrl())) return false;
                if ("conti".equals(r.getUrl().getScheme())) {        // the Connect button of the page
                    offline = false;
                    show(R.string.connecting, 0, true);
                    check(0);
                    return true;
                }
                if (r.isForMainFrame() && r.getUrl().getScheme() != null && r.getUrl().getScheme().startsWith("http"))
                    startOrToast(new Intent(Intent.ACTION_VIEW, r.getUrl()));
                return true;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) {
                    loaded = null;
                    offline = false;
                    prefs.edit().remove("seen").apply();       // there was no copy to open
                    explain(Answer.NONE, false);
                }
            }

            @Override
            public void onReceivedHttpAuthRequest(WebView v, HttpAuthHandler h, String host, String realm) {
                signIn(h, host, realm);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> result, FileChooserParams p) {
                if (chooser != null) chooser.onReceiveValue(null);
                chooser = result;
                try {
                    startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), PICK_FILE);
                    return true;
                } catch (Exception e) {
                    chooser = null;
                    return false;
                }
            }
        });
        web.setDownloadListener((url, agent, disposition, type, length) -> {
            if (sameServer(Uri.parse(url))) download(url, URLUtil.guessFileName(url, disposition, type), type);
        });
    }

    private void signIn(HttpAuthHandler h, String host, String realm) {
        String expected = Uri.parse(loaded == null ? "" : loaded).getHost();
        if (expected == null || !expected.equalsIgnoreCase(host)) { h.cancel(); return; }
        String[] saved = h.useHttpAuthUsernamePassword() ? web.getHttpAuthUsernamePassword(host, realm) : null;
        if (saved != null && saved.length == 2) { h.proceed(saved[0], saved[1]); return; }
        View form = getLayoutInflater().inflate(R.layout.sign_in, null);
        EditText name = form.findViewById(R.id.name), password = form.findViewById(R.id.password);
        new AlertDialog.Builder(this).setTitle(R.string.sign_in).setView(form).setCancelable(false)
                .setPositiveButton(R.string.sign_in, (d, w) -> {
                    String n = name.getText().toString().trim(), p = password.getText().toString();
                    web.setHttpAuthUsernamePassword(host, realm, n, p);
                    prefs.edit().putString("realm", realm).apply();
                    h.proceed(n, p);
                })
                .setNegativeButton(R.string.cancel, (d, w) -> { h.cancel(); loaded = null; askAddress(); })
                .show();
    }

    private void download(String url, String name, String type) {
        String[] saved = web.getHttpAuthUsernamePassword(Uri.parse(url).getHost(), prefs.getString("realm", ""));
        worker.execute(() -> {
            Uri file = null;
            String done;
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setConnectTimeout(8000);
                c.setReadTimeout(30000);
                if (saved != null && saved.length == 2)
                    c.setRequestProperty("Authorization", "Basic " + Base64.encodeToString((saved[0] + ":" + saved[1]).getBytes("UTF-8"), Base64.NO_WRAP));
                if (c.getResponseCode() != 200) throw new java.io.IOException("HTTP " + c.getResponseCode());
                ContentValues v = new ContentValues();
                v.put(MediaStore.Downloads.DISPLAY_NAME, name);
                v.put(MediaStore.Downloads.MIME_TYPE, type);
                v.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                file = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                try (InputStream in = c.getInputStream(); OutputStream out = getContentResolver().openOutputStream(file)) {
                    byte[] b = new byte[16384];
                    for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
                }
                done = getString(R.string.downloaded, name);
            } catch (Exception e) {
                if (file != null) getContentResolver().delete(file, null, null);
                done = getString(R.string.not_downloaded);
            }
            final String message = done;
            runOnUiThread(() -> toast(message));
        });
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request != PICK_FILE || chooser == null) return;
        chooser.onReceiveValue(result == RESULT_OK && data != null && data.getData() != null ? new Uri[]{data.getData()} : null);
        chooser = null;
    }

    @Override
    public void onBackPressed() {
        if (gate.getVisibility() == View.VISIBLE) { super.onBackPressed(); return; }
        // the page closes a window or goes back to its first view; when there is nothing left to close, leave
        web.evaluateJavascript("typeof goBack==='function'&&goBack()", r -> { if (!"true".equals(r)) moveTaskToBack(true); });
    }
}
