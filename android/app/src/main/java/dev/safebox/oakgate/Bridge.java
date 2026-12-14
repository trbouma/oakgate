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
    private boolean claimed;

    void close() {
        pending = null;
        port = null;
    }

    void open(Consumer<String> channel) {
        close();
        port = channel;
        port.accept("oakgate-nfc-v1");
    }

    void receive(String message, long now) {
        if (port == null) return;
        if (message.equals("cancel:" + pending)) {
            pending = null;
        } else if (message.matches("read_card:[0-9a-f-]{36}")) {
            pending = message.substring("read_card:".length());
            deadline = now + TIMEOUT;
            claimed = false;
        }
    }

    boolean claim(String id, long now) {
        if (claimed || pending == null || !pending.equals(id) || now >= deadline) return false;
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
