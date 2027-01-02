package io.github.riccardo2791.conti;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.app.KeyguardManager;
import android.content.ComponentName;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Environment;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.CookieManager;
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
    private static final String SETTINGS = "io.github.riccardo2791.conti.SETTINGS";
    private static final long GRACE = 60_000;        // out of the app for less than this, the lock does not come back
    private enum Answer { OK, OTHER, NONE }

    private final ExecutorService worker = Executors.newCachedThreadPool();
    private SharedPreferences prefs;
    private WebView web;
    private View gate, busy;
    private TextView title, text;
    private EditText address;
    private Button first, second, third;
    private ValueCallback<Uri[]> chooser;
    private String loaded;          // address shown in the page, null until it has been opened
    // they belong to the process: once it has been closed, the app opens locked
    private static boolean unlocked;
    private static long left;
    private boolean asking, askOnResume, offering, settings;
    private long refused;
    private boolean proposing, tapped;      // tapped: opened from the notice of an update
    private int round;              // every check has a number: late answers of older checks are ignored

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        prefs = Update.prefs(this);
        web = findViewById(R.id.web);
        gate = findViewById(R.id.gate);
        busy = findViewById(R.id.busy);
        title = findViewById(R.id.title);
        text = findViewById(R.id.text);
        address = findViewById(R.id.address);
        first = findViewById(R.id.first);
        second = findViewById(R.id.second);
        third = findViewById(R.id.third);
        address.setOnEditorActionListener((v, action, key) -> {
            if (action == EditorInfo.IME_ACTION_GO || key != null) { saveAddress(); return true; }
            return false;
        });
        setUpWeb();
        protect();
        settings = SETTINGS.equals(getIntent().getAction()) && state == null;
        tapped = Update.OPEN.equals(getIntent().getAction()) && state == null;
        Update.schedule(this);
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        if (SETTINGS.equals(i.getAction())) settings = true;
        if (Update.OPEN.equals(i.getAction())) tapped = true;
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (lockOn() && unlocked && SystemClock.elapsedRealtime() - left > GRACE) unlocked = false;
        askOnResume = !asking && SystemClock.elapsedRealtime() - refused > 1500;
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (locked()) {
            showLocked();
            if (askOnResume) unlock();
            askOnResume = false;
        } else proceed();
    }

    private void proceed() {
        if (server() == null) askAddress();
        else if (settings) showSettings();
        else if (address.getVisibility() != View.VISIBLE) check(0);
    }

    @Override
    protected void onStop() {
        super.onStop();
        left = SystemClock.elapsedRealtime();
        CookieManager.getInstance().flush();      // stays signed in even if the app is closed right away
    }

    @Override
    protected void onDestroy() {
        worker.shutdownNow();
        web.destroy();
        super.onDestroy();
    }

    private String server() { return prefs.getString("server", null); }

    // ---------------------------------------------------------------- the lock

    private boolean lockOn() { return prefs.getBoolean("lock", false) && server() != null; }

    private boolean locked() { return lockOn() && !unlocked; }

    /** A fingerprint, a face or the code of the phone: whatever the owner uses to open it. */
    private boolean canLock() {
        if (!getSystemService(KeyguardManager.class).isDeviceSecure()) return false;
        return Build.VERSION.SDK_INT < 30 || getSystemService(BiometricManager.class).canAuthenticate(
                BiometricManager.Authenticators.BIOMETRIC_WEAK | BiometricManager.Authenticators.DEVICE_CREDENTIAL) == BiometricManager.BIOMETRIC_SUCCESS;
    }

    /** With the lock on, the list of recent apps does not show what was on the screen. */
    private void protect() {
        boolean on = prefs.getBoolean("lock", false);
        if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(!on);
        else if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
    }

    private void showLocked() {
        round++;                                    // late answers must not bring the page back
        show(R.string.locked_title, 0, false);
        button(first, R.string.unlock, v -> unlock());
    }

    private void unlock() {
        if (!getSystemService(KeyguardManager.class).isDeviceSecure()) {     // the phone has no lock any more: only who knew the code can have removed it
            setLock(false);
            toast(getString(R.string.lock_gone));
            proceed();
            return;
        }
        authenticate(R.string.unlock_title, () -> { address.setVisibility(View.GONE); proceed(); });
    }

    private void authenticate(int head, Runnable then) {
        if (asking) return;
        asking = true;
        BiometricPrompt.Builder b = new BiometricPrompt.Builder(this).setTitle(getString(head)).setConfirmationRequired(false);
        if (Build.VERSION.SDK_INT >= 30)
            b.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_WEAK | BiometricManager.Authenticators.DEVICE_CREDENTIAL);
        else b.setDeviceCredentialAllowed(true);
        try {
            b.build().authenticate(new CancellationSignal(), getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
                @Override
                public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult r) {
                    asking = false;
                    unlocked = true;
                    left = SystemClock.elapsedRealtime();
                    if (!isDestroyed()) then.run();
                }

                @Override
                public void onAuthenticationError(int code, CharSequence message) {
                    asking = false;
                    refused = SystemClock.elapsedRealtime();
                }
            });
        } catch (RuntimeException e) {
            asking = false;
            toast(getString(R.string.cannot_open));
        }
    }

    private void setLock(boolean on) {
        prefs.edit().putBoolean("lock", on).apply();
        protect();
    }

    /** Offered once, to who is already signed in. Later it is in the settings of the app. */
    private void offerLock() {
        String session = CookieManager.getInstance().getCookie(server());
        if (offering || prefs.contains("lock") || session == null || !session.contains("conti=") || !canLock()) return;
        offering = true;
        new AlertDialog.Builder(this).setTitle(R.string.offer_title).setMessage(R.string.offer_text)
                .setPositiveButton(R.string.offer_yes, (d, w) -> authenticate(R.string.lock_turn_on, () -> { setLock(true); toast(getString(R.string.lock_is_on)); }))
                .setNegativeButton(R.string.offer_no, (d, w) -> setLock(false)).setCancelable(false)
                .setOnDismissListener(d -> offering = false).show();
    }

    /** Opened by keeping the icon of the app pressed. */
    private void showSettings() {
        settings = true;
        round++;
        boolean on = prefs.getBoolean("lock", false);
        show(R.string.settings_title, 0, false);
        text.setText(getString(R.string.settings_text, server(), Update.version(this), getString(on ? R.string.lock_is_on : canLock() ? R.string.lock_is_off : R.string.lock_missing)));
        text.setVisibility(View.VISIBLE);
        if (on) button(first, R.string.lock_turn_off, v -> authenticate(R.string.lock_turn_off, () -> { setLock(false); showSettings(); }));
        else if (canLock()) button(first, R.string.lock_turn_on, v -> authenticate(R.string.lock_turn_on, () -> { setLock(true); showSettings(); }));
        button(second, R.string.change_address, v -> askAddress());
        button(third, R.string.back_to_page, v -> { settings = false; check(0); });
    }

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
                if (mine != round || isDestroyed() || locked()) return;
                if (answer == Answer.OK) open(server);
                else explain(answer, seconds > 0);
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
        gate.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        if (!server.equals(loaded)) {
            loaded = server;
            web.loadUrl(server + "/");
        }
        offerLock();
        lookForUpdate(server);
    }

    // ---------------------------------------------------------------- new versions, loaded on the server by an administrator

    private void lookForUpdate(String server) {
        final boolean now = tapped;
        tapped = false;
        worker.execute(() -> {
            final Update u = Update.ask(getApplicationContext(), server);
            if (u != null) runOnUiThread(() -> {
                if (isDestroyed() || locked() || offering || proposing) return;
                if (u.code > Update.installed(this)) {
                    if (now || prefs.getInt("later", 0) != u.code || System.currentTimeMillis() - prefs.getLong("later_at", 0) > 86_400_000L) propose(server, u);
                } else if (Build.VERSION.SDK_INT >= 33 && !prefs.contains("asked") && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                    prefs.edit().putBoolean("asked", true).apply();
                    requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 0);
                }
            });
        });
    }

    private void propose(String server, Update u) {
        proposing = true;
        new AlertDialog.Builder(this).setTitle(getString(R.string.update_title, u.version))
                .setMessage(getString(R.string.update_text, u.file()))
                .setPositiveButton(R.string.update_yes, (d, w) -> {
                    toast(getString(R.string.update_loading));
                    worker.execute(() -> {
                        boolean done = u.save(getApplicationContext(), server);
                        runOnUiThread(() -> {
                            if (isDestroyed()) return;
                            toast(getString(done ? R.string.update_saved : R.string.update_failed, u.file()));
                            if (done) startOrToast(new Intent(DownloadManager.ACTION_VIEW_DOWNLOADS));
                        });
                    });
                })
                .setNegativeButton(R.string.update_later, (d, w) -> prefs.edit().putInt("later", u.code).putLong("later_at", System.currentTimeMillis()).apply())
                .setOnDismissListener(d -> proposing = false).show();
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
            button(second, R.string.try_again, v -> check(0));
            button(third, R.string.change_address, v -> askAddress());
        } else if (!installed && needsTailscale()) {
            show(R.string.missing_title, R.string.missing_text, false);
            button(first, R.string.install, v -> startOrToast(new Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=" + TAILSCALE))));
            button(second, R.string.try_again, v -> check(0));
            button(third, R.string.change_address, v -> askAddress());
        } else {
            show(R.string.silent_title, R.string.silent_text, false);
            button(first, R.string.try_again, v -> check(0));
            if (installed) button(second, R.string.open_tailscale, v -> openTailscale());
            button(third, R.string.change_address, v -> askAddress());
        }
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
        for (View v : new View[]{address, first, second, third}) v.setVisibility(View.GONE);
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(gate.getWindowToken(), 0);
    }

    private void button(Button b, int label, View.OnClickListener action) {
        b.setText(label);
        b.setOnClickListener(action);
        b.setVisibility(View.VISIBLE);
    }

    private void askAddress() {
        settings = false;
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
        web.setBackgroundColor(getColor(R.color.page));
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (sameServer(r.getUrl())) return false;
                if (r.isForMainFrame() && r.getUrl().getScheme() != null && r.getUrl().getScheme().startsWith("http"))
                    startOrToast(new Intent(Intent.ACTION_VIEW, r.getUrl()));
                return true;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) { loaded = null; if (!locked()) explain(Answer.NONE, false); }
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

    private void download(String url, String name, String type) {
        String session = CookieManager.getInstance().getCookie(url);
        worker.execute(() -> {
            Uri file = null;
            String done;
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setConnectTimeout(8000);
                c.setReadTimeout(30000);
                if (session != null) c.setRequestProperty("Cookie", session);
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
        if (locked()) { moveTaskToBack(true); return; }
        if (settings) { settings = false; check(0); return; }
        if (gate.getVisibility() == View.VISIBLE) { super.onBackPressed(); return; }
        // the page closes a window or goes back to its first view; when there is nothing left to close, leave
        web.evaluateJavascript("typeof goBack==='function'&&goBack()", r -> { if (!"true".equals(r)) moveTaskToBack(true); });
    }
}
