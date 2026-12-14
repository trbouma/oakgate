package dev.safebox.oakgate;

import android.app.Activity;
import android.content.Intent;
import android.nfc.*;
import android.nfc.tech.Ndef;
import android.os.*;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.*;
import java.io.IOException;
import java.util.concurrent.atomic.AtomicBoolean;

public final class CardActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final AtomicBoolean tapped = new AtomicBoolean();
    private final Bridge bridge = Bridge.INSTANCE;
    private Bridge.Request request;
    private String id;
    private long start;
    private volatile boolean done, armed;
    private boolean readerEnabled;
    private static void trace(String event) { android.util.Log.i("OakGatePOS", event); }
    private NfcAdapter adapter;
    private TextView prompt, detail;
    private Button confirm;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        Intent intent = getIntent();
        if (!Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null
                || !intent.getData().toString().matches("oakgatepos://card/[a-f0-9-]{36}")) {
            finish();
            return;
        }
        id = intent.getData().getLastPathSegment();
        start = SystemClock.elapsedRealtime();
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        int pad = (int)(24 * getResources().getDisplayMetrics().density);
        panel.setPadding(pad, pad, pad, pad);
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.reader);
        panel.addView(icon);
        prompt = new TextView(this);
        prompt.setTextSize(23);
        prompt.setGravity(Gravity.CENTER);
        prompt.setPadding(0, pad, 0, pad/2);
        prompt.setText(R.string.waiting);
        panel.addView(prompt);
        detail = new TextView(this);
        detail.setGravity(Gravity.CENTER);
        detail.setTextSize(17);
        detail.setPadding(0, 0, 0, pad);
        panel.addView(detail);
        confirm = new Button(this);
        confirm.setText(R.string.write);
        confirm.setVisibility(View.GONE);
        confirm.setFilterTouchesWhenObscured(true);
        confirm.setOnClickListener(v -> enable());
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
            readerEnabled = true;
            trace("Foreground reader enabled");
        }
        begin();
    }

    private void begin() {
        long now = SystemClock.elapsedRealtime();
        request = bridge.claim(id, now);
        if (request == null) {
            if (now - start < 4000) handler.postDelayed(this::begin, 50);
            else {
                trace("No matching request");
                prompt.setText(R.string.failed);
                handler.postDelayed(() -> end("timeout"), 3000);
            }
            return;
        }
        trace("Request claimed");
        if (!readerEnabled || !adapter.isEnabled()) { end("disabled"); return; }
        handler.postDelayed(() -> end("timeout"), request.expires - now);
        if (request.write) {
            prompt.setText(R.string.confirm);
            detail.setText(R.string.warning);
            confirm.setVisibility(View.VISIBLE);
        } else enable();
    }

    private void enable() {
        if (done || !request.valid(SystemClock.elapsedRealtime())) { end("cancelled"); return; }
        confirm.setVisibility(View.GONE);
        prompt.setText(R.string.title);
        switch (request.purpose) {
            case "payment": detail.setText(getString(R.string.payment, request.label)); break;
            case "record": detail.setText(getString(R.string.record, request.label)); break;
            case "balance": detail.setText(R.string.balance); break;
            case "write": detail.setText(R.string.hold); break;
            case "verify": detail.setText(R.string.verify); break;
            default: end("unsupported"); return;
        }
        trace("Ready: " + request.purpose);
        armed = true;
    }

    // Android dispatches reader callbacks off the main thread. One tap per explicit action.
    private void tap(Tag tag) {
        if (done) return;
        if (!armed) {
            trace("Tap before ready");
            handler.post(() -> {
                if (!done && !armed) Toast.makeText(this, R.string.early, Toast.LENGTH_SHORT).show();
            });
            return;
        }
        if (!tapped.compareAndSet(false, true)) return;
        trace("Tag received");
        handler.post(() -> detail.setText(R.string.checking));
        String result;
        try { result = transact(tag); }
        catch (IOException | FormatException | SecurityException | IllegalStateException e) {
            result = "interrupted";
        }
        String response = result;
        handler.post(() -> awaitRemoval(tag, response));
    }

    private void awaitRemoval(Tag tag, String response) {
        if (done) return;
        trace(response.contains(":") ? "Read accepted" : "Card operation finished");
        detail.setText(R.string.remove);
        boolean waiting;
        try {
            waiting = adapter.ignore(tag, 400, () -> end(response), handler);
        } catch (IllegalStateException | SecurityException e) {
            waiting = false;
        }
        // On devices without a removal callback, allow time to lift the card.
        handler.postDelayed(() -> end(response), waiting ? 7000 : 1800);
    }

    private String transact(Tag tag) throws IOException, FormatException {
        try (Ndef ndef = Ndef.get(tag)) {
            if (ndef == null) return "unsupported";
            ndef.connect();
            if (request.write) {
                if (!ndef.isWritable()) return "locked";
                NdefMessage card = new NdefMessage(NdefRecord.createMime(Bridge.MIME, request.payload));
                if (ndef.getMaxSize() < card.getByteArrayLength()) return "small";
                if (done || !request.valid(SystemClock.elapsedRealtime())) return "cancelled";
                ndef.writeNdefMessage(card);
                return "written";
            }
            NdefMessage read = ndef.getNdefMessage();
            if (read == null) return "mismatch";
            NdefRecord[] records = read.getRecords();
            NdefRecord first = records[0];
            return request.verify(records.length, first.getTnf() == NdefRecord.TNF_MIME_MEDIA,
                    first.getType(), first.getPayload());
        }
    }

    private void end(String result) {
        if (done) return;
        done = true;
        handler.removeCallbacksAndMessages(null);
        if (request != null) bridge.complete(request, result, SystemClock.elapsedRealtime());
        finish();
    }

    @Override protected void onPause() {
        end("cancelled");
        if (readerEnabled) {
            adapter.disableReaderMode(this);
            trace("Foreground reader disabled");
        }
        super.onPause();
    }
}
