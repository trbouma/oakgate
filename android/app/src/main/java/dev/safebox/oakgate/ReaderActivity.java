package dev.safebox.oakgate;

import android.app.Activity;
import android.content.Intent;
import android.nfc.*;
import android.nfc.tech.Ndef;
import android.os.*;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.*;

public final class ReaderActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Bridge bridge = Bridge.INSTANCE;
    private NfcAdapter adapter;
    private String id;
    private long start;
    private boolean reading, done, enabled;
    private volatile boolean armed;
    private TextView label;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        Intent intent = getIntent();
        if (!Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null ||
                !intent.getData().toString().matches("oakgatereader://scan/[0-9a-f-]{36}")) {
            finish();
            return;
        }
        id = intent.getData().getLastPathSegment();
        start = SystemClock.elapsedRealtime();
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        label = new TextView(this);
        label.setTextSize(21);
        label.setGravity(Gravity.CENTER);
        label.setText(R.string.connecting);
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.reader);
        panel.addView(icon);
        label.setPadding(32, 48, 32, 0);
        panel.addView(label);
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
            adapter.enableReaderMode(this, tag -> {
                if (armed) handler.post(() -> read(tag));
            }, NfcAdapter.FLAG_READER_NFC_A | NfcAdapter.FLAG_READER_NFC_B
                    | NfcAdapter.FLAG_READER_NFC_F | NfcAdapter.FLAG_READER_NFC_V, null);
            enabled = true;
        }
        begin();
    }

    private void begin() {
        long now = SystemClock.elapsedRealtime();
        if (!bridge.claim(id, now)) {
            if (now - start < 4000) handler.postDelayed(this::begin, 50);
            else end("timeout");
            return;
        }
        reading = true;
        if (adapter == null) { end("unsupported"); return; }
        if (!enabled || !adapter.isEnabled()) { end("disabled"); return; }
        handler.postDelayed(() -> end("timeout"), Bridge.TIMEOUT - (now - start));
        label.setText(bridge.isRecord() ? R.string.record : R.string.read);
        armed = true;
    }

    private void read(Tag tag) {
        if (!armed || done) return;
        armed = false;
        String value;
        try {
            value = parse(tag);
        } catch (IllegalStateException | SecurityException e) {
            value = "invalid_card";
        }
        String result = value;
        label.setText(R.string.remove);
        boolean waiting;
        try {
            waiting = adapter.ignore(tag, 400, () -> end(result), handler);
        } catch (IllegalStateException | SecurityException e) {
            waiting = false;
        }
        handler.postDelayed(() -> end(result), waiting ? 7000 : 1800);
    }

    private String parse(Tag tag) {
        Ndef ndef = Ndef.get(tag);
        NdefMessage message = ndef == null ? null : ndef.getCachedNdefMessage();
        if (message == null) return "invalid_card";
        NdefRecord[] records = message.getRecords();
        if (records.length != 1) return "invalid_card";
        NdefRecord r = records[0];
        return Bridge.parse(records.length, r.getTnf() == NdefRecord.TNF_MIME_MEDIA,
                r.getType(), r.getPayload());
    }

    private void end(String result) {
        if (done) return;
        done = true;
        armed = false;
        handler.removeCallbacksAndMessages(null);
        if (reading) bridge.complete(id, result, SystemClock.elapsedRealtime());
        finish();
    }

    @Override protected void onPause() {
        if (enabled) adapter.disableReaderMode(this);
        end("cancelled");
        super.onPause();
    }
}
