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
    private long deadline;
    private boolean claimed, record;
    private long suspendedUntil;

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
        pending = null;
        port = null;
        suspendedUntil = 0;
    }

    void open(Consumer<String> channel) {
        close();
        port = channel;
        port.accept("oakgate-wallet-v3");
    }

    void receive(String message, long now) {
        if (port == null || message == null || message.length() > 64) return;
        if (message.equals("wallet_probe")) {
            port.accept("oakgate-wallet-v3");
            return;
        }
        if (message.equals("cancel:" + pending)) {
            pending = null;
        } else if ((pending == null || now >= deadline)
                && message.matches("read_(card|record):[0-9a-f-]{36}")) {
            record = message.startsWith("read_record:");
            pending = message.substring(message.indexOf(':') + 1);
            deadline = now + TIMEOUT;
            claimed = false;
        }
    }

    boolean claim(String id, long now) {
        if (isSuspended() || claimed || pending == null || !pending.equals(id) || now >= deadline) return false;
        claimed = true;
        return true;
    }

    void complete(String id, String result, long now) {
        if (!claimed || pending == null || !pending.equals(id)) return;
        pending = null;
        if (now < deadline) port.accept(id + ":" + result);
    }

    static String parse(int count, boolean mime, byte[] type, byte[] bytes) {
        if (count != 1 || !mime || !Arrays.equals(type,
                "application/vnd.oakgate.card".getBytes(StandardCharsets.US_ASCII))
                || bytes.length < 100 || bytes.length > 400) return "invalid_card";
        return "card_read:" + Base64.getEncoder().encodeToString(bytes);
    }
}
