package dev.safebox.oakgate;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Base64;

// Service ...970 pins the exact canonical one-credit Clear Brazil request
// checked by SmartThing's qr_contract.h. Only the quote ID varies in the QR.
// The final four BLE bytes are the POS expiry, outside the payment request.
final class PosRequest {
    private static final String PREFIX = "\250aa\001aduClear credit transferaix ";
    private static final String SUFFIX = "am\201x\037https://brazil-mint.safebox.dev"
            + "as\365at\201\243aaxsnprofile1qqs2afryyvqrlhc6jfxczx3w8v6uge6gv0pqmddcpct63j736eh5l3gprfmhxue69uhhxur4wfkxjmn99eekzen9vfhhstnyv4mqcft54d"
            + "ag\201\202anb17atenostrautcmu-008057f10479383fbmp\364";
    final String code, match;
    final long expires;

    private PosRequest(String ref, long expires) throws GeneralSecurityException {
        byte[] cbor = (PREFIX + ref + SUFFIX).getBytes(StandardCharsets.ISO_8859_1);
        code = "creqA" + Base64.getUrlEncoder().encodeToString(cbor);
        match = Refill.code(code.getBytes(StandardCharsets.US_ASCII), 4);
        this.expires = expires;
    }

    static PosRequest parse(byte[] packet, long now) {
        if (packet == null || packet.length != 20) return null;
        long expiry = Integer.toUnsignedLong(ByteBuffer.wrap(packet).getInt(16));
        if (expiry <= now || expiry - now > 300) return null;
        StringBuilder ref = new StringBuilder(32);
        for (int i=0; i<16; i++) {
            ref.append(Character.forDigit((packet[i] & 255) >> 4,16));
            ref.append(Character.forDigit(packet[i] & 15,16));
        }
        try { return new PosRequest(ref.toString(), expiry); }
        catch (GeneralSecurityException e) { return null; }
    }

    boolean same(PosRequest other) {
        return other != null && expires == other.expires && code.equals(other.code);
    }
}
