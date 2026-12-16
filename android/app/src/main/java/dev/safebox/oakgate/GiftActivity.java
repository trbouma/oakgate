package dev.safebox.oakgate;

import android.app.Activity;
import android.content.Intent;
import android.nfc.*;
import android.nfc.tech.Ndef;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;

public final class GiftActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Bridge bridge = Bridge.INSTANCE;
    private final AtomicBoolean tapped = new AtomicBoolean();
    private NfcAdapter adapter;
    private GiftRequest request;
    private TextView label;
    private Button confirm, cancel;
    private long start;
    private String id;
    private boolean done, enabled;
    private volatile boolean armed;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        Intent intent = getIntent();
        if (state != null || !Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null ||
                !intent.getData().toString().matches("oakgatereader://gift/[0-9a-f-]{36}")) {
            finish();
            return;
        }
        id = intent.getData().getLastPathSegment();
        start = SystemClock.elapsedRealtime();
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        label = new TextView(this);
        label.setGravity(Gravity.CENTER);
        label.setTextSize(21);
        label.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        label.setPadding(32, 48, 32, 32);
        label.setText(R.string.connecting);
        panel.addView(label);
        confirm = new Button(this);
        confirm.setVisibility(View.GONE);
        confirm.setFilterTouchesWhenObscured(true);
        confirm.setText(R.string.gift_write);
        confirm.setOnClickListener(v -> arm());
        panel.addView(confirm);
        cancel = new Button(this);
        cancel.setText(R.string.cancel);
        cancel.setOnClickListener(v -> end("cancelled"));
        panel.addView(cancel);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(panel);
        setContentView(scroll);
    }

    @Override protected void onResume() {
        super.onResume();
        if (isFinishing()) return;
        adapter = NfcAdapter.getDefaultAdapter(this);
        if (adapter != null && adapter.isEnabled()) {
            adapter.enableReaderMode(this, this::tap, NfcAdapter.FLAG_READER_NFC_A
                    | NfcAdapter.FLAG_READER_NFC_B | NfcAdapter.FLAG_READER_NFC_F
                    | NfcAdapter.FLAG_READER_NFC_V, null);
            enabled = true;
        }
        begin();
    }

    private void begin() {
        long now = SystemClock.elapsedRealtime();
        request = bridge.claimGift(id, now);
        if (request == null) {
            if (now - start < 4000) handler.postDelayed(this::begin, 50);
            else end("timeout");
            return;
        }
        if (!enabled) { end(adapter == null ? "unsupported" : "disabled"); return; }
        handler.postDelayed(() -> end("timeout"), request.expires - now);
        if (request.write) {
            label.setText(R.string.gift_confirm);
            confirm.setVisibility(View.VISIBLE);
        } else arm();
    }

    private void arm() {
        if (done || !request.valid(SystemClock.elapsedRealtime())) { end("cancelled"); return; }
        confirm.setVisibility(View.GONE);
        label.setText(request.write ? R.string.gift_hold : R.string.gift_check);
        armed = true;
    }

    private void tap(Tag tag) {
        if (!armed || !tapped.compareAndSet(false, true)) return;
        handler.post(() -> { if (!done) label.setText(R.string.gift_checking); });
        String value;
        try (Ndef ndef = Ndef.get(tag)) {
            if (ndef == null) value = "unsupported";
            else {
                ndef.connect();
                value = request.transact(new TagCard(ndef), SystemClock::elapsedRealtime);
            }
        } catch (Exception e) { value = "interrupted"; }
        final String result = value;
        handler.post(() -> {
            if (done) return;
            if ("confirm_overwrite".equals(result)) {
                armed = false;
                label.setText(R.string.gift_warning);
                confirm.setText(R.string.gift_overwrite);
                confirm.setOnClickListener(v -> {
                    if (!request.confirmOverwrite(SystemClock.elapsedRealtime())) { end("cancelled"); return; }
                    confirm.setVisibility(View.GONE);
                    label.setText(R.string.gift_retap);
                    tapped.set(false);
                    armed = true;
                });
                confirm.setVisibility(View.VISIBLE);
                return;
            }
            armed = false;
            cancel.setVisibility(View.GONE);
            label.setText(getString(R.string.gift_remove, getString(outcome(result))));
            // Keep the result legible even if the card is lifted immediately.
            // Return before the bridge deadline even if removal isn't detected.
            long now = SystemClock.elapsedRealtime();
            long budget = Math.max(0, request.expires - now - 500);
            long visibleUntil = now + Math.min(1600, budget);
            boolean waiting;
            try {
                waiting = adapter.ignore(tag, 400, () -> {
                    if (!done) handler.postDelayed(() -> end(result),
                            Math.max(0, visibleUntil - SystemClock.elapsedRealtime()));
                }, handler);
            } catch (IllegalStateException | SecurityException e) { waiting = false; }
            handler.postDelayed(() -> end(result), Math.min(budget, waiting ? 7000 : 1800));
        });
    }

    private int outcome(String result) {
        if (result.startsWith("gift_read:")) {
            if (!request.write) return R.string.gift_match;
            return request.wroteCard() ? R.string.gift_written : R.string.gift_existing;
        }
        switch (result) {
            case "locked": return R.string.gift_locked;
            case "small": return R.string.gift_small;
            case "unsupported": return R.string.gift_unsupported;
            case "occupied": return R.string.gift_occupied;
            case "mismatch": return R.string.gift_mismatch;
            default: return R.string.gift_unconfirmed;
        }
    }

    private static final class TagCard implements GiftRequest.Card {
        private final Ndef ndef;
        private byte[] fingerprint;
        public byte[] fingerprint() { return fingerprint; }
        TagCard(Ndef ndef) { this.ndef = ndef; }

        public byte[] read() throws Exception {
            fingerprint = null;
            NdefMessage message = ndef.getNdefMessage();
            if (message == null && !ndef.isConnected()) return null;
            byte[] current = classify(message);
            // Never trust an empty live result if discovery already saw other data.
            if (current != null && current.length == 0) {
                byte[] cached = classify(ndef.getCachedNdefMessage());
                if (cached == null || cached.length != 0) return null;
            }
            byte[] id = ndef.getTag().getId();
            if (message != null && (current == null || current.length > 0) && id != null && id.length > 0) {
                MessageDigest digest = MessageDigest.getInstance("SHA-256");
                digest.update((byte) id.length);
                digest.update(id);
                fingerprint = digest.digest(message.toByteArray());
            }
            return current;
        }

        private byte[] classify(NdefMessage message) {
            if (message == null) return new byte[0];
            NdefRecord[] records = message.getRecords();
            if (records.length != 1 || records[0].getId().length != 0) return null;
            NdefRecord r = records[0];
            if (r.getTnf() == NdefRecord.TNF_EMPTY) return new byte[0];
            if (r.getTnf() != NdefRecord.TNF_MIME_MEDIA || r.getPayload().length != 100 ||
                    !Arrays.equals(r.getType(), GiftRequest.MIME.getBytes(StandardCharsets.US_ASCII))) return null;
            return r.getPayload();
        }

        public boolean writable() { return ndef.isWritable(); }
        private NdefMessage message(byte[] bytes) {
            return new NdefMessage(NdefRecord.createMime(GiftRequest.MIME, bytes));
        }
        public boolean fits(byte[] bytes) { return ndef.getMaxSize() >= message(bytes).getByteArrayLength(); }
        public void write(byte[] bytes) throws Exception { ndef.writeNdefMessage(message(bytes)); }
    }

    private void end(String result) {
        if (done) return;
        done = true;
        armed = false;
        handler.removeCallbacksAndMessages(null);
        if (request != null) bridge.complete(id, result, SystemClock.elapsedRealtime());
        finish();
    }

    @Override protected void onPause() {
        end("cancelled");
        if (enabled) adapter.disableReaderMode(this);
        super.onPause();
    }
}
