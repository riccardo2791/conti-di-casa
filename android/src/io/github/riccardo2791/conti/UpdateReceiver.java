package io.github.riccardo2791.conti;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** After an update: says it is done. Only Android can reach it. */
public class UpdateReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        if (!Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction())) return;
        Update.schedule(c);
        Update.notice(c, c.getString(R.string.update_done), c.getString(R.string.update_done_text, Update.version(c)), Intent.ACTION_MAIN);
    }
}
