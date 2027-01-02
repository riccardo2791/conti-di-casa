package io.github.riccardo2791.conti;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.widget.Toast;

/** What Android says about an update: it wants a confirmation, it failed, it is done. Not reachable by other apps. */
public class UpdateReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction())) {
            Update.schedule(c);
            Update.notice(c, c.getString(R.string.update_done), c.getString(R.string.update_done_text, Update.version(c)), Intent.ACTION_MAIN);
            return;
        }
        if (!Update.OPEN.equals(i.getAction())) return;
        int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = i.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null) c.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED)
            Toast.makeText(c, R.string.update_failed, Toast.LENGTH_LONG).show();
    }
}
