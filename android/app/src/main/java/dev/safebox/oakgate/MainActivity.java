package dev.safebox.oakgate;

import androidx.browser.customtabs.CustomTabsCallback;

public final class MainActivity extends TabActivity {
    // Late callbacks from a previous tab must not take over the new bridge.
    private static Object current;
    private final Object owner = new Object();
    private android.net.Uri page;

    @Override protected void onCreate(android.os.Bundle state) {
        String link = android.content.Intent.ACTION_VIEW.equals(getIntent().getAction())
                ? getIntent().getDataString() : null;
        page = android.net.Uri.parse(Bridge.HOME + Reconnect.path(link));
        // A second tab must not displace an active reader or transfer.
        if (link == null || !Bridge.INSTANCE.hasLiveRequest(android.os.SystemClock.elapsedRealtime())) {
            current = owner;
        }
        android.content.SharedPreferences envelopes = getApplicationContext()
                .getSharedPreferences("collection", MODE_PRIVATE);
        Bridge.INSTANCE.clearEnvelope = key -> envelopes.edit().remove(key).apply();
        super.onCreate(state);
    }

    @Override protected android.net.Uri startPage() { return page; }
    @Override protected boolean ownsSession() { return current == owner; }

    @Override protected boolean externalNavigation(int event) {
        // Chrome starts, then aborts a navigation when handing an intent to Android.
        // Suspend claims until we know whether the page was actually replaced.
        Bridge bridge = Bridge.INSTANCE;
        if (event == CustomTabsCallback.NAVIGATION_STARTED) {
            return bridge.suspendForIntent(android.os.SystemClock.elapsedRealtime());
        }
        if (event == CustomTabsCallback.NAVIGATION_FAILED || event == CustomTabsCallback.NAVIGATION_ABORTED) {
            return bridge.resumeAfterIntent(android.os.SystemClock.elapsedRealtime());
        }
        if (event == CustomTabsCallback.NAVIGATION_FINISHED && bridge.isSuspended()) {
            bridge.close();
            resetChannel();
        }
        return false;
    }
}
