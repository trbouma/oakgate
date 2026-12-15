package dev.safebox.oakgate;

import java.util.ArrayList;
import java.util.Base64;
import org.junit.Test;
import static org.junit.Assert.*;

public class GiftTest {
    static final String ID = "d205d86f-81d2-4352-9305-7ee35afeaca1";
    static final String PAYLOAD = Base64.getEncoder().encodeToString(
            ("OGG1" + new String(new char[96])).getBytes(java.nio.charset.StandardCharsets.US_ASCII));
    final Bridge bridge = new Bridge();
    final ArrayList<String> output = new ArrayList<>();

    static class Card implements GiftRequest.Card {
        int writes;
        byte[] value = new byte[0];
        boolean writable = true, fits = true;
        public byte[] read() { return value; }
        public boolean writable() { return writable; }
        public boolean fits(byte[] ignored) { return fits; }
        public void write(byte[] bytes) { writes++; value = bytes; }
    }

    GiftRequest start(String action) throws Exception {
        bridge.open(output::add);
        String value = action.equals("write_gift") ? PAYLOAD : Base64.getEncoder().encodeToString(
                java.security.MessageDigest.getInstance("SHA-256").digest(Base64.getDecoder().decode(PAYLOAD)));
        bridge.receive(action + ":" + ID + ":" + value, 1);
        assertFalse(bridge.claim(ID, 2));
        return bridge.claimGift(ID, 2);
    }

    @Test public void separateHandshakeAndClaims() {
        bridge.open(output::add);
        bridge.receive("gift_probe", 0);
        assertEquals("oakgate-gift-v1", output.get(1));
        bridge.receive("write_gift:" + ID + ":" + Base64.getEncoder().encodeToString(new byte[100]), 1);
        assertNull(bridge.claimGift(ID, 2));
        bridge.receive("read_record:" + ID, 3);
        assertNull(bridge.claimGift(ID, 4));
        assertTrue(bridge.claim(ID, 4));
        assertTrue(bridge.isRecord());
    }

    @Test public void blankOnlyAndPhysicalReadBack() throws Exception {
        GiftRequest r = start("write_gift");
        Card card = new Card();
        assertEquals("gift_read:" + PAYLOAD, r.transact(card, () -> 3));
        assertEquals("gift_read:" + PAYLOAD, r.transact(card, () -> 3));
        assertEquals(1, card.writes);
        Card bad = new Card() {
            public void write(byte[] bytes) { value = new byte[100]; }
        };
        assertEquals("mismatch", r.transact(bad, () -> 3));
        assertNull(bridge.claimGift(ID, 4));
    }

    @Test public void refuseOtherDataAndUnsafeTags() throws Exception {
        GiftRequest r = start("write_gift");
        Card c = new Card();
        c.value = null;
        assertEquals("occupied", r.transact(c, () -> 2));
        c.value = new byte[100];
        assertEquals("mismatch", r.transact(c, () -> 2));
        c.value = new byte[0];
        c.writable = false;
        assertEquals("locked", r.transact(c, () -> 2));
        c.writable = true;
        c.fits = false;
        assertEquals("small", r.transact(c, () -> 2));
        assertEquals(0, c.writes);
    }

    @Test public void verifyNeverWrites() throws Exception {
        Card c = new Card();
        GiftRequest r = start("verify_gift");
        assertEquals("mismatch", r.transact(c, () -> 3));
        c.value = Base64.getDecoder().decode(PAYLOAD);
        assertEquals("gift_read:" + PAYLOAD, r.transact(c, () -> 3));
        assertEquals(0, c.writes);
    }

    @Test public void expiryAndCancellationFenceWrites() throws Exception {
        GiftRequest r = start("write_gift");
        Card c = new Card() {
            public boolean fits(byte[] bytes) { bridge.close(); return true; }
        };
        assertEquals("cancelled", r.transact(c, () -> 3));
        assertEquals(0, c.writes);
        r = start("write_gift");
        assertEquals("cancelled", r.transact(c, () -> 30001));
        bridge.receive("cancel:" + ID, 4);
        assertFalse(r.valid(5));
    }
}
