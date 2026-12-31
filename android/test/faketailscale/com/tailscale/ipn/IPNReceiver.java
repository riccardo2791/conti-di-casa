package com.tailscale.ipn;

public class IPNReceiver extends android.content.BroadcastReceiver {
    @Override
    public void onReceive(android.content.Context c, android.content.Intent i) { android.util.Log.i("FakeTailscale", i.getAction()); }
}
