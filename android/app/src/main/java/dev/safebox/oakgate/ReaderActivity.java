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
    private boolean reading, done;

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
        TextView label = new TextView(this);
        label.setTextSize(21);
        label.setGravity(Gravity.CENTER);
        label.setText(R.string.read);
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
        if (!isFinishing()) begin();
    }

    private void begin() {
        // Chrome can deliver the launch intent before the page's message.
        if (!bridge.claim(id, SystemClock.elapsedRealtime())) {
            if (SystemClock.elapsedRealtime() - start < 1500) handler.postDelayed(this::begin, 50);
            else finish();
            return;
        }
        reading = true;
        adapter = NfcAdapter.getDefaultAdapter(this);
        if (adapter == null) { end("unsupported"); return; }
        if (!adapter.isEnabled()) { end("disabled"); return; }
        handler.postDelayed(() -> end("timeout"), Bridge.TIMEOUT);
        adapter.enableReaderMode(this, this::read, NfcAdapter.FLAG_READER_NFC_A
                | NfcAdapter.FLAG_READER_NFC_B | NfcAdapter.FLAG_READER_NFC_F
                | NfcAdapter.FLAG_READER_NFC_V, null);
    }

    private void read(Tag tag) {
        Ndef ndef = Ndef.get(tag);
        NdefMessage message = ndef == null ? null : ndef.getCachedNdefMessage();
        if (message == null) {
            handler.post(() -> end("invalid_card"));
            return;
        }
        NdefRecord[] records = message.getRecords();
        NdefRecord r = records[0];
        String result = Bridge.parse(records.length, r.getTnf() == NdefRecord.TNF_MIME_MEDIA,
                r.getType(), r.getPayload());
        handler.post(() -> end(result));
    }

    private void end(String result) {
        if (done) return;
        done = true;
        handler.removeCallbacksAndMessages(null);
        if (reading) bridge.complete(id, result, SystemClock.elapsedRealtime());
        finish();
    }

    @Override protected void onPause() {
        if (adapter != null && reading) adapter.disableReaderMode(this);
        end("cancelled");
        super.onPause();
    }
}
