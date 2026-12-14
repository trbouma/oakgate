package dev.safebox.oakgate;

import androidx.browser.customtabs.CustomTabsCallback;

public final class MainActivity extends TabActivity {
    @Override protected void onCreate(android.os.Bundle state) {
        Bridge.INSTANCE.setTrace(event -> android.util.Log.i("OakGatePOS", event));
        super.onCreate(state);
    }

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
