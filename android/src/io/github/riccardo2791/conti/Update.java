package io.github.riccardo2791.conti;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.os.Build;
import android.webkit.CookieManager;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.UUID;

/** A version of this app handed out by the server. Android installs it only if it is signed like the one in use. */
final class Update {
    static final String OPEN = "io.github.riccardo2791.conti.UPDATE";
    private static final int JOB = 1, NOTICE = 1, MAX = 50_000_000;

    final int code;
    final String version;
    private final String sha;

    private Update(JSONObject o) throws Exception {
        code = o.getInt("code");
        version = o.getString("version");
        sha = o.getString("sha");
    }

    /** The name is the one Activity.getPreferences used before: address and lock are in there. */
    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("MainActivity", Context.MODE_PRIVATE); }

    private static PackageInfo self(Context c) {
        try { return c.getPackageManager().getPackageInfo(c.getPackageName(), 0); } catch (PackageManager.NameNotFoundException e) { throw new IllegalStateException(e); }
    }

    static int installed(Context c) { return (int) self(c).getLongVersionCode(); }

    static String version(Context c) { return self(c).versionName; }

    /** What the server hands out, or null: nothing there, not signed in, older server, no answer. Tells the server which version is in use here. */
    static Update ask(Context c, String server) {
        SharedPreferences p = prefs(c);
        String id = p.getString("phone", null);
        if (id == null) p.edit().putString("phone", id = UUID.randomUUID().toString()).apply();
        try {
            HttpURLConnection h = connect(server + "/api/app");
            h.setRequestProperty("X-Conti-Phone", id);
            h.setRequestProperty("X-Conti-Code", String.valueOf(installed(c)));
            h.setRequestProperty("X-Conti-Version", version(c));
            h.setRequestProperty("X-Conti-Model", (Build.MANUFACTURER + " " + Build.MODEL).replaceAll("[^ -~]", ""));
            byte[] b = read(h, 10_000);
            return new Update(new JSONObject(new String(b, "UTF-8")).getJSONObject("app"));
        } catch (Exception e) {
            return null;
        }
    }

    private static HttpURLConnection connect(String url) throws IOException {
        HttpURLConnection h = (HttpURLConnection) new URL(url).openConnection();
        h.setConnectTimeout(8000);
        h.setReadTimeout(30000);
        h.setInstanceFollowRedirects(false);
        String session = CookieManager.getInstance().getCookie(url);
        if (session != null) h.setRequestProperty("Cookie", session);
        return h;
    }

    private static byte[] read(HttpURLConnection h, int max) throws IOException {
        try {
            if (h.getResponseCode() != 200) throw new IOException("HTTP " + h.getResponseCode());
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (InputStream in = h.getInputStream()) {
                byte[] b = new byte[16384];
                for (int n; (n = in.read(b)) > 0; ) {
                    out.write(b, 0, n);
                    if (out.size() > max) throw new IOException("too large");
                }
            }
            return out.toByteArray();
        } finally {
            h.disconnect();
        }
    }

    /** Downloads, checks, and hands the file to Android, which asks the person (see UpdateReceiver). False if it did not work. */
    boolean install(Context c, String server) {
        File file = new File(c.getCacheDir(), "update.apk");
        PackageInstaller installer = c.getPackageManager().getPackageInstaller();
        int id = -1;
        try {
            byte[] data = read(connect(server + "/api/app/file"), MAX);
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(data)) hex.append(String.format("%02x", b));
            if (!hex.toString().equals(sha)) return false;
            try (OutputStream out = new FileOutputStream(file)) { out.write(data); }
            PackageInfo i = c.getPackageManager().getPackageArchiveInfo(file.getPath(), 0);
            if (i == null || !c.getPackageName().equals(i.packageName) || i.getLongVersionCode() <= installed(c)) return false;
            for (PackageInstaller.SessionInfo old : installer.getMySessions()) installer.abandonSession(old.getSessionId());
            PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
            p.setAppPackageName(c.getPackageName());
            p.setSize(data.length);
            id = installer.createSession(p);
            try (PackageInstaller.Session s = installer.openSession(id)) {
                try (OutputStream out = s.openWrite("app", 0, data.length)) { out.write(data); s.fsync(out); }
                // Android adds the outcome to this request, so it has to be mutable; it can only reach our own receiver
                s.commit(PendingIntent.getBroadcast(c, 0, new Intent(c, UpdateReceiver.class).setAction(OPEN),
                        PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0)).getIntentSender());
            }
            return true;
        } catch (Exception e) {
            if (id >= 0) try { installer.abandonSession(id); } catch (RuntimeException ignored) { }
            return false;
        } finally {
            file.delete();
        }
    }

    // ---------------------------------------------------------------- with the app closed

    /** Twice a day, when there is a network. Android chooses the moment. */
    static void schedule(Context c) {
        JobScheduler s = c.getSystemService(JobScheduler.class);
        if (s.getPendingJob(JOB) == null)
            s.schedule(new JobInfo.Builder(JOB, new ComponentName(c, UpdateJob.class)).setPeriodic(12 * 3_600_000L)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build());
    }

    /** One notice for each version. */
    static void look(Context c) {
        String server = prefs(c).getString("server", null);
        Update u = server == null ? null : ask(c, server);
        if (u == null || u.code <= installed(c) || prefs(c).getInt("noticed", 0) == u.code) return;
        if (notice(c, c.getString(R.string.update_title, u.version), c.getString(R.string.update_notice), OPEN))
            prefs(c).edit().putInt("noticed", u.code).apply();
    }

    static boolean notice(Context c, String title, String text, String action) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        if (!m.areNotificationsEnabled()) return false;
        m.createNotificationChannel(new NotificationChannel("updates", c.getString(R.string.update_channel), NotificationManager.IMPORTANCE_DEFAULT));
        m.notify(NOTICE, new Notification.Builder(c, "updates").setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle(title).setContentText(text).setAutoCancel(true)
                .setContentIntent(PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class).setAction(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE)).build());
        return true;
    }
}
