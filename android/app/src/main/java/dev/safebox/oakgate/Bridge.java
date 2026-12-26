package dev.safebox.oakgate;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;
import java.util.function.Consumer;

// All operations are on the main thread. Never persist a card or a pending request.
final class Bridge {
    static final String HOME = "https://oakgate.safebox.dev";
    static final Bridge INSTANCE = new Bridge();
    static final int TIMEOUT = 30_000;
    private Consumer<String> port;
    private String pending;
    private GiftRequest gift;
    private Refill refill;
    private byte[] collection;
    Consumer<String> clearEnvelope = key -> {};
    private long deadline;
    private boolean claimed, record, scanningPayment;
    private long suspendedUntil;

    private void clearRequest() {
        if (gift != null) gift.cancel();
        gift = null;
        refill = null;
        collection = null;
        scanningPayment = false;
        pending = null;
    }

    boolean hasLiveRequest(long now) { return pending != null && now < deadline; }

    boolean isSuspended() { return suspendedUntil != 0; }

    boolean suspendForIntent(long now) {
        if (port == null || isSuspended() || (pending != null && claimed)) return false;
        suspendedUntil = now + 1800;
        return true;
    }

    boolean resumeAfterIntent(long now) {
        if (!isSuspended() || now >= suspendedUntil) return false;
        suspendedUntil = 0;
        return true;
    }

    boolean isRecord() { return record; }

    void close() {
        clearRequest();
        port = null;
        suspendedUntil = 0;
    }

    void open(Consumer<String> channel) {
        close();
        port = channel;
        port.accept("oakgate-wallet-v3");
    }

    void receive(String message, long now) {
        if (port == null || message == null) return;
        if (message.equals("refill_probe")) {
            port.accept("oakgate-refill-v1");
            return;
        }
        if (message.startsWith("refill:")) {
            if (pending != null && now < deadline) return;
            Refill next = Refill.parse(message);
            if (next == null) return;
            clearRequest();
            refill = next;
            pending = next.id;
            deadline = now + TIMEOUT;
            claimed = false;
            return;
        }
        if (message.length() > 192) return;
        if (message.matches("collect_done:[A-Za-z0-9+/]{108}")) {
            clearEnvelope.accept(message.substring(13));
            return;
        }
        if (message.equals("pos_probe")) {
            port.accept("oakgate-pos-scan-v1");
            return;
        }
        if (message.startsWith("pos_scan:")) {
            if (hasLiveRequest(now) ||
                    !message.matches("pos_scan:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")) return;
            clearRequest();
            scanningPayment = true;
            pending = message.substring(9);
            deadline = now + TIMEOUT;
            claimed = false;
            return;
        }
        if (message.equals("collect_probe")) {
            port.accept("oakgate-collect-v1");
            return;
        }
        if (message.startsWith("collect:")) {
            if (hasLiveRequest(now) || !message.matches("collect:[0-9a-f-]{36}:[A-Za-z0-9+/]{108}")) return;
            byte[] ticket = Base64.getDecoder().decode(message.substring(45));
            if (ticket.length != 81 || ticket[16] != 4) return;
            clearRequest();
            collection = ticket;
            pending = message.substring(8,44);
            deadline = now + TIMEOUT;
            claimed = false;
            return;
        }
        if (message.equals("wallet_probe")) {
            port.accept("oakgate-wallet-v3");
            return;
        }
        if (message.equals("gift_probe")) {
            port.accept(GiftRequest.CAPABILITY);
            return;
        }
        if (message.equals("cancel:" + pending)) {
            clearRequest();
        } else if ((pending == null || now >= deadline)
                && message.matches("read_(card|record):[0-9a-f-]{36}")) {
            clearRequest();
            record = message.startsWith("read_record:");
            pending = message.substring(message.indexOf(':') + 1);
            deadline = now + TIMEOUT;
            claimed = false;
        } else if (pending == null || now >= deadline) {
            GiftRequest next = GiftRequest.parse(message, now);
            if (next == null) return;
            clearRequest();
            gift = next;
            pending = gift.id;
            deadline = gift.expires;
            claimed = false;
        }
    }

    byte[] claimCollection(String id, long now) {
        if (collection == null || !take(id, now)) return null;
        deadline = now + 150_000;
        return collection.clone();
    }

    Refill claimRefill(String id, long now) {
        if (refill == null || !take(id, now)) return null;
        deadline = now + 150_000;
        return refill;
    }

    GiftRequest claimGift(String id, long now) {
        return gift != null && take(id, now) ? gift : null;
    }

    boolean claimPayment(String id, long now) {
        if (!scanningPayment || !take(id, now)) return false;
        deadline = now + 150_000;
        return true;
    }

    boolean claim(String id, long now) {
        return !scanningPayment && collection == null && refill == null && gift == null && take(id, now);
    }

    private boolean take(String id, long now) {
        if (isSuspended() || claimed || pending == null || !pending.equals(id) || now >= deadline) return false;
        claimed = true;
        return true;
    }

    void complete(String id, String result, long now) {
        if (!claimed || pending == null || !pending.equals(id)) return;
        clearRequest();
        if (now < deadline) port.accept(id + ":" + result);
    }

    String parseRead(int count, boolean mime, byte[] type, byte[] bytes) {
        if (!record && count == 1 && mime && GiftRequest.credential(bytes)
                && Arrays.equals(type, GiftRequest.MIME.getBytes(StandardCharsets.US_ASCII))) {
            return "gift_read:" + Base64.getEncoder().encodeToString(bytes);
        }
        return parse(count, mime, type, bytes);
    }

    static String parse(int count, boolean mime, byte[] type, byte[] bytes) {
        if (count != 1 || !mime || !Arrays.equals(type,
                "application/vnd.oakgate.card".getBytes(StandardCharsets.US_ASCII))
                || bytes.length < 100 || bytes.length > 400) return "invalid_card";
        return "card_read:" + Base64.getEncoder().encodeToString(bytes);
    }
}
