package dev.safebox.oakgate;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;
import java.util.function.Consumer;

// One purpose and one foreground tap per verified POS request.
final class Bridge {
    static final String HOME = "https://pos.oakgate.safebox.dev";
    static final String MIME = "application/vnd.oakgate.card";
    static final String GIFT_MIME = "application/vnd.oakgate.gift";
    static final Bridge INSTANCE = new Bridge();
    static final int TIMEOUT = 30_000;
    private Consumer<String> port;
    private Request pending;
    private long suspendedUntil;

    boolean isSuspended() { return suspendedUntil != 0; }

    boolean suspendForIntent(long now) {
        if (port == null || isSuspended() || (pending != null && pending.claimed)) return false;
        suspendedUntil = now + 1800;
        trace.accept("Awaiting intent dispatch");
        return true;
    }

    boolean resumeAfterIntent(long now) {
        if (!isSuspended() || now >= suspendedUntil) return false;
        suspendedUntil = 0;
        trace.accept("Original POS page retained");
        return true;
    }
    private Consumer<String> trace = ignored -> {};

    void setTrace(Consumer<String> sink) { trace = sink; }

    static final class Request {
        final String id;
        final String purpose, label;
        final boolean write;
        final byte[] payload;
        final long expires;
        volatile boolean cancelled;
        private boolean claimed;

        Request(String id, String purpose, String label, byte[] payload, long expires) {
            this.id = id;
            this.purpose = purpose;
            this.label = label;
            this.write = purpose.equals("write");
            this.payload = payload;
            this.expires = expires;
        }

        boolean valid(long now) { return !cancelled && now < expires; }

        String verify(int count, boolean mime, byte[] type, byte[] raw) {
            if ((purpose.equals("payment") || purpose.equals("balance")) && Arrays.equals(type, GIFT_MIME.getBytes(StandardCharsets.US_ASCII))) {
                if (count != 1 || !mime
                        || raw.length != 100 || raw[0]!='O' || raw[1]!='G' || raw[2]!='G' || raw[3]!='1')
                    return "mismatch";
                return purpose + ":" + Base64.getEncoder().encodeToString(raw);
            }
            if (write || count != 1 || !mime || !Arrays.equals(type, MIME.getBytes(StandardCharsets.US_ASCII))
                    || raw.length < 100 || raw.length > 400) return "mismatch";
            if (purpose.equals("verify") && !Arrays.equals(raw, payload)) return "mismatch";
            // Non-issuance reads support other homes. The server validates issuer and authority.
            String result = purpose.equals("verify") ? "verified" : purpose;
            return result + ":" + Base64.getEncoder().encodeToString(raw);
        }
    }

    private void clear() {
        if (pending != null) pending.cancelled = true;
        pending = null;
    }

    void close() {
        trace.accept(pending == null ? "Port closed" : "Pending request invalidated by navigation");
        clear();
        suspendedUntil = 0;
        port = null;
    }

    void open(Consumer<String> channel) {
        close();
        port = channel;
        channel.accept("oakgate-pos-nfc-v1");
    }

    // Accept only the current issuer's OGC2 layout. OakGate authenticates the bytes.
    static boolean validPayload(byte[] raw) {
        byte[] origin = "https://oakgate.safebox.dev".getBytes(StandardCharsets.US_ASCII);
        return raw.length == 6 + origin.length + 63 + 92
                && raw[0]=='O' && raw[1]=='G' && raw[2]=='C' && raw[3]=='2'
                && raw[4]==0 && raw[5]==origin.length
                && Arrays.equals(origin, Arrays.copyOfRange(raw, 6, 6+origin.length));
    }

    void receive(String message, long now) {
        if (port == null || message.length() > 600) { trace.accept("No port or oversized command"); return; }
        if (message.equals("pos_probe")) {
            port.accept("oakgate-pos-nfc-v1");
            return;
        }
        if (message.equals("pos_ready")) {
            port.accept("pos_reads_v1");
            trace.accept("POS page connected to native NFC");
            return;
        }
        if (pending != null && message.equals("cancel:" + pending.id)) {
            clear();
            return;
        }
        if (pending != null && pending.valid(now)) { trace.accept("Busy"); return; }
        trace.accept("Command received");
        String[] parts = message.split(":", 3);
        if (parts.length != 3 || !parts[1].matches("[a-f0-9-]{36}")) return;
        String purpose = parts[0], label = parts[2];
        if (purpose.equals("payment") || purpose.equals("record") || purpose.equals("balance")) {
            if (label.trim().isEmpty() || label.length() > 200
                    || label.codePoints().anyMatch(c -> Character.isISOControl(c)
                        || Character.getType(c) == Character.FORMAT)) return;
            pending = new Request(parts[1], purpose, label, null, now + TIMEOUT);
            trace.accept("Read staged: " + purpose);
            return;
        }
        if (!purpose.equals("write") && !purpose.equals("verify")) return;
        byte[] payload;
        try { payload = Base64.getDecoder().decode(parts[2]); }
        catch (IllegalArgumentException e) { return; }
        if (!validPayload(payload)) { trace.accept("Unexpected issuer or card format"); return; }
        trace.accept(parts[0].equals("write") ? "Write staged" : "Verify staged");
        pending = new Request(parts[1], purpose, "", payload, now + TIMEOUT);
    }

    Request claim(String id, long now) {
        if (isSuspended() || pending == null || pending.claimed || !pending.valid(now) || !pending.id.equals(id)) return null;
        pending.claimed = true;
        return pending;
    }

    void complete(Request request, String result, long now) {
        if (request != pending || !request.claimed || !request.valid(now)) return;
        clear();
        port.accept(request.id + ":" + result);
    }
}
