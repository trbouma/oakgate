package dev.safebox.oakgate;

import java.util.*;
import org.junit.Test;
import static org.junit.Assert.*;

public class IssuanceTest {
    final Bridge bridge = new Bridge();
    final List<String> out = new ArrayList<>();
    final String id = UUID.randomUUID().toString();
    final byte[] raw = new byte[188];
    final String encoded;

    public IssuanceTest() {
        byte[] origin = "https://oakgate.safebox.dev".getBytes();
        System.arraycopy("OGC2".getBytes(),0,raw,0,4);
        raw[5] = (byte) origin.length;
        System.arraycopy(origin,0,raw,6,origin.length);
        encoded = Base64.getEncoder().encodeToString(raw);
        bridge.open(out::add);
    }

    @Test public void requestRequiresBoundPortAndValidIssuer() {
        String command = "write:" + id + ":";
        raw[7] = 0;
        bridge.receive(command + Base64.getEncoder().encodeToString(raw), 1);
        bridge.receive(command + "!!!!", 1);
        assertNull(bridge.claim(id, 2));
        bridge.close();
        bridge.receive(command + encoded, 2);
        assertNull(bridge.claim(id, 3));
    }

    @Test public void writeIsSingleUseAndSeparateFromRead() {
        bridge.receive("write:" + id + ":" + encoded, 0);
        assertNull(bridge.claim("other", 1));
        Bridge.Request request = bridge.claim(id, 2);
        assertTrue(request.write);
        assertNull(bridge.claim(id, 3));
        assertEquals("mismatch", request.verify(1,true,Bridge.MIME.getBytes(),raw));
        bridge.complete(request, "written", 4);
        bridge.complete(request, "late", 5);
        assertEquals(Arrays.asList("oakgate-pos-nfc-v1", id + ":written"), out);
    }

    @Test public void compareOnlyOneMatchingRecord() {
        bridge.receive("verify:" + id + ":" + encoded, 1);
        Bridge.Request request = bridge.claim(id, 2);
        byte[] type = Bridge.MIME.getBytes();
        assertEquals("verified:" + encoded,request.verify(1,true,type,raw));
        assertEquals("mismatch",request.verify(2,true,type,raw));
        assertEquals("mismatch",request.verify(1,false,type,raw));
        assertEquals("mismatch",request.verify(1,true,new byte[1],raw));
        raw[187]++;
        assertEquals("mismatch",request.verify(1,true,type,raw));
    }

    @Test public void cancellationExpiryAndNavigationPreventLateWrite() {
        String msg = "write:" + id + ":" + encoded;
        bridge.receive(msg, 0);
        assertNull(bridge.claim(id, 30000));
        bridge.receive(msg, 30001);
        Bridge.Request request = bridge.claim(id, 30002);
        bridge.receive("cancel:" + id, 30003);
        assertFalse(request.valid(30004));
        bridge.receive(msg, 30005);
        request = bridge.claim(id, 30006);
        bridge.close();
        assertFalse(request.valid(30007));
        bridge.complete(request, "written", 30008);
        assertEquals(1,out.size());
    }

    @Test public void intentAbortRetainsOnlyOriginalRequest() {
        bridge.receive("write:" + id + ":" + encoded, 0);
        assertTrue(bridge.suspendForIntent(10));
        assertNull(bridge.claim(id, 20));
        assertTrue(bridge.resumeAfterIntent(40));
        assertNull(bridge.claim("other", 45));
        assertNotNull(bridge.claim(id, 50));
        assertFalse(bridge.suspendForIntent(60));
    }

    @Test public void pageReplacementAndSlowNavigationFailClosed() {
        assertTrue(bridge.suspendForIntent(1));
        bridge.receive("verify:" + id + ":" + encoded, 2);
        assertFalse(bridge.resumeAfterIntent(2000));
        assertNull(bridge.claim(id, 2001));
        bridge.close();
        bridge.open(out::add);
        assertNull(bridge.claim(id, 2002));
    }

    @Test public void scopedReadsSurviveIntentAndCannotWrite() {
        for (String purpose : List.of("payment", "balance", "record")) {
            bridge.receive(purpose + ":" + id + ":test", 1);
            assertTrue(bridge.suspendForIntent(2));
            assertTrue(bridge.resumeAfterIntent(3));
            Bridge.Request request = bridge.claim(id, 4);
            assertFalse(request.write);
            assertNull(request.payload);
            assertEquals("mismatch",request.verify(1,true,Bridge.MIME.getBytes(),new byte[99]));
            assertEquals("mismatch",request.verify(1,true,Bridge.MIME.getBytes(),new byte[401]));
            assertEquals("mismatch",request.verify(2,true,Bridge.MIME.getBytes(),raw));
            assertEquals("mismatch",request.verify(1,true,new byte[0],raw));
            String result = request.verify(1,true,Bridge.MIME.getBytes(),raw);
            assertEquals(purpose + ":" + encoded, result);
            bridge.complete(request, result, 5);
            assertEquals(id + ":" + result, out.get(out.size()-1));
        }
    }

    @Test public void readsRequireAnAllowedPurposeAndLabel() {
        bridge.receive("arbitrary:" + id + ":test", 1);
        bridge.receive("payment:" + id + ":", 2);
        assertNull(bridge.claim(id, 3));
        bridge.receive("payment:" + id + ":1 sat", 4);
        bridge.receive("cancel:" + id, 5);
        assertNull(bridge.claim(id, 6));
    }
}
