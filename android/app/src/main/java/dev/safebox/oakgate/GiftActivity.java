package dev.safebox.oakgate;

import android.app.Activity;
import android.content.Intent;
import android.nfc.*;
import android.nfc.tech.Ndef;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;

public final class GiftActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Bridge bridge = Bridge.INSTANCE;
    private final AtomicBoolean tapped = new AtomicBoolean();
    private NfcAdapter adapter;
    private GiftRequest request;
    private TextView label;
    private Button confirm;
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
        label.setPadding(32, 48, 32, 32);
        label.setText(R.string.connecting);
        panel.addView(label);
        confirm = new Button(this);
        confirm.setVisibility(View.GONE);
        confirm.setFilterTouchesWhenObscured(true);
        confirm.setText(R.string.gift_write);
        confirm.setOnClickListener(v -> arm());
        panel.addView(confirm);
        Button cancel = new Button(this);
        cancel.setText(R.string.cancel);
        cancel.setOnClickListener(v -> end("cancelled"));
        panel.addView(cancel);
        setContentView(panel);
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
            label.setText(R.string.remove);
            boolean waiting;
            try { waiting = adapter.ignore(tag, 400, () -> end(result), handler); }
            catch (IllegalStateException | SecurityException e) { waiting = false; }
            handler.postDelayed(() -> end(result), waiting ? 7000 : 1800);
        });
    }

    private static final class TagCard implements GiftRequest.Card {
        private final Ndef ndef;
        TagCard(Ndef ndef) { this.ndef = ndef; }

        public byte[] read() throws Exception {
            NdefMessage message = ndef.getNdefMessage();
            if (message == null && !ndef.isConnected()) return null;
            byte[] current = classify(message);
            // Never trust an empty live result if discovery already saw other data.
            if (current != null && current.length == 0) {
                byte[] cached = classify(ndef.getCachedNdefMessage());
                if (cached == null || cached.length != 0) return null;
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
