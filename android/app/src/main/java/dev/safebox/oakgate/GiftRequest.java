package dev.safebox.oakgate;

import java.security.MessageDigest;
import java.util.Base64;

// Only the verified wallet message port supplies credentials. Never put them in an Intent.
final class GiftRequest {
    static final String MIME = "application/vnd.oakgate.gift";
    static final String CAPABILITY = "oakgate-gift-v1";
    final String id;
    final boolean write;
    final long expires;
    private final byte[] expected;
    private volatile boolean cancelled;
    private boolean wrote;

    boolean wroteCard() { return wrote; }
    private volatile byte[] pendingOverwrite;
    private volatile boolean approved;

    private GiftRequest(String id, boolean write, long expires, byte[] bytes) {
        this.id = id;
        this.write = write;
        this.expires = expires;
        expected = bytes;
    }

    static GiftRequest parse(String message, long now) {
        String[] parts = message.split(":", -1);
        if (parts.length != 3 || !(parts[0].equals("write_gift") || parts[0].equals("verify_gift"))
                || !parts[1].matches("[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
                || parts[2].length() != (parts[0].equals("write_gift") ? 136 : 44)) return null;
        try {
            byte[] bytes = Base64.getDecoder().decode(parts[2]);
            if (!Base64.getEncoder().encodeToString(bytes).equals(parts[2])) return null;
            if (parts[0].equals("write_gift") ? !credential(bytes) : bytes.length != 32) return null;
            return new GiftRequest(parts[1], parts[0].equals("write_gift"), now + Bridge.TIMEOUT, bytes);
        } catch (IllegalArgumentException e) { return null; }
    }

    private static boolean credential(byte[] bytes) {
        return bytes != null && bytes.length == 100 && bytes[0] == 'O' && bytes[1] == 'G'
                && bytes[2] == 'G' && bytes[3] == '1';
    }

    boolean valid(long now) { return !cancelled && now < expires; }
    void cancel() { cancelled = true; }

    interface Card {
        // Empty array means a blank tag. Null means unexpected data.
        byte[] read() throws Exception;
        // Local fingerprint of the tag ID and full NDEF message from the last read.
        byte[] fingerprint();
        boolean writable();
        boolean fits(byte[] bytes);
        void write(byte[] bytes) throws Exception;
    }

    boolean confirmOverwrite(long now) {
        if (!write || !valid(now) || pendingOverwrite == null || approved) return false;
        approved = true;
        return true;
    }

    String transact(Card card, java.util.function.LongSupplier clock) throws Exception {
        if (!valid(clock.getAsLong())) return "cancelled";
        wrote = false;
        byte[] bytes = card.read();
        if (!valid(clock.getAsLong())) return "cancelled";
        if (!write) return bytes == null ? "occupied" : check(bytes);

        boolean retry = pendingOverwrite != null;
        if (retry) {
            if (!approved) return "confirm_overwrite";
            // Consume consent before checking the second tap, including failed attempts.
            byte[] previous = pendingOverwrite;
            pendingOverwrite = null;
            approved = false;
            if (!MessageDigest.isEqual(previous, card.fingerprint())) return "mismatch";
        } else if (MessageDigest.isEqual(expected, bytes)) {
            return check(bytes);
        }
        if (!card.writable()) return "locked";
        if (!card.fits(expected.clone())) return "small";
        if (!retry && (bytes == null || bytes.length > 0)) {
            byte[] fingerprint = card.fingerprint();
            if (fingerprint == null) return "occupied";
            pendingOverwrite = fingerprint.clone();
            return "confirm_overwrite";
        }
        if (!valid(clock.getAsLong())) return "cancelled";
        card.write(expected.clone());
        wrote = true;
        bytes = card.read();
        if (!valid(clock.getAsLong())) return "cancelled";
        return check(bytes);
    }

    private String check(byte[] bytes) throws Exception {
        if (!credential(bytes) || !MessageDigest.isEqual(expected,
                write ? bytes : MessageDigest.getInstance("SHA-256").digest(bytes))) return "mismatch";
        return "gift_read:" + Base64.getEncoder().encodeToString(bytes);
    }
}
