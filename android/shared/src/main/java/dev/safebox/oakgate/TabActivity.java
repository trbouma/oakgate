package dev.safebox.oakgate;

import android.app.Activity;
import android.content.ComponentName;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.widget.Button;
import android.widget.Toast;
import androidx.browser.customtabs.*;

public abstract class TabActivity extends Activity {
    private static final Uri HOME = Uri.parse(Bridge.HOME);
    private final Bridge bridge = Bridge.INSTANCE;
    private CustomTabsSession session;
    private boolean bound, verified, loaded;
    private Button open;
    private boolean channelRequested;

    protected Uri startPage() { return HOME; }
    protected boolean ownsSession() { return true; }

    protected final void resetChannel() { channelRequested = false; }

    protected boolean externalNavigation(int event) { return false; }

    private void connectPage() {
        if (loaded && verified && session != null && !channelRequested) {
            // Requesting a channel itself triggers another origin validation callback.
            // Only a new navigation may start another request.
            channelRequested = true;
            if (!session.requestPostMessageChannel(HOME, HOME, new Bundle())) {
                Toast.makeText(this, R.string.association, Toast.LENGTH_LONG).show();
            }
        }
    }

    private final CustomTabsCallback callback = new CustomTabsCallback() {
        @Override public void onRelationshipValidationResult(int relation, Uri origin,
                boolean valid, Bundle extras) {
            if (!ownsSession()) return;
            if (relation != CustomTabsService.RELATION_USE_AS_ORIGIN || !HOME.equals(origin)) return;
            android.util.Log.i("OakGateTab", "Origin verified: " + valid);
            verified = valid;
            if (!valid) {
                bridge.close();
                Toast.makeText(TabActivity.this, R.string.association,
                        Toast.LENGTH_LONG).show();
            }
            connectPage();
        }

        @Override public void onNavigationEvent(int event, Bundle extras) {
            if (!ownsSession()) return;
            if (loaded && verified && externalNavigation(event)) return;
            if (event == NAVIGATION_STARTED || event == NAVIGATION_FAILED || event == NAVIGATION_ABORTED) {
                loaded = channelRequested = false;
                bridge.close();
            } else if (event == NAVIGATION_FINISHED) {
                loaded = true;
                connectPage();
            }
        }

        @Override public void onMessageChannelReady(Bundle extras) {
            if (!ownsSession()) return;
            if (verified && loaded && channelRequested && session != null) {
                android.util.Log.i("OakGateTab", "Message channel ready");
                CustomTabsSession current = session;
                bridge.open(message -> current.postMessage(message, null));
            }
        }

        @Override public void onPostMessage(String message, Bundle extras) {
            if (!ownsSession()) return;
            if (verified && loaded) bridge.receive(message, SystemClock.elapsedRealtime());
        }
    };

    private final CustomTabsServiceConnection connection = new CustomTabsServiceConnection() {
        @Override public void onCustomTabsServiceConnected(ComponentName name, CustomTabsClient client) {
            if (!ownsSession()) return;
            client.warmup(0);
            session = client.newSession(callback);
            if (session == null) {
                open.setText(R.string.unavailable);
                return;
            }
            session.validateRelationship(CustomTabsService.RELATION_USE_AS_ORIGIN, HOME, null);
            open.setEnabled(true);
            launch();
        }

        @Override public void onServiceDisconnected(ComponentName name) {
            if (!ownsSession()) return;
            bridge.close();
            verified = loaded = channelRequested = false;
            session = null;
            open.setEnabled(false);
            open.setText(R.string.disconnect);
        }
    };

    private void launch() {
        if (!ownsSession()) return;
        loaded = channelRequested = false;
        bridge.close();
        CustomTabsIntent tab = new CustomTabsIntent.Builder(session).setShowTitle(true).build();
        tab.intent.setPackage("com.android.chrome");
        tab.launchUrl(this, startPage());
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!ownsSession()) {
            finish();
            return;
        }
        open = new Button(this);
        open.setText(R.string.open_home);
        open.setEnabled(false);
        open.setOnClickListener(v -> launch());
        setContentView(open);
        bound = CustomTabsClient.bindCustomTabsService(this, "com.android.chrome", connection);
        if (!bound) open.setText(R.string.install);
    }

    @Override protected void onDestroy() {
        if (ownsSession()) bridge.close();
        verified = loaded = channelRequested = false;
        session = null;
        if (bound) unbindService(connection);
        super.onDestroy();
    }
}
