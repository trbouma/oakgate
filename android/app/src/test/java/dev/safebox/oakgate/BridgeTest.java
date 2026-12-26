package dev.safebox.oakgate;

import java.util.ArrayList;
import java.util.Base64;
import org.junit.Test;
import static org.junit.Assert.*;

public class BridgeTest {
    private static final String ID = "d205d86f-81d2-4352-9305-7ee35afeaca1";
    private final Bridge bridge = new Bridge();
    private final ArrayList<String> output = new ArrayList<>();

    @Test public void paymentScanRequiresSeparateLiveClaim() {
        bridge.open(output::add);
        bridge.receive("pos_probe",1);
        assertEquals("oakgate-pos-scan-v1",output.get(1));
        bridge.receive("pos_scan:"+ID,2);
        assertFalse(bridge.claim(ID,3));
        assertNull(bridge.claimCollection(ID,4));
        assertNull(bridge.claimRefill(ID,5));
        assertFalse(bridge.claimPayment("other",6));
        assertTrue(bridge.claimPayment(ID,7));
        assertFalse(bridge.claimPayment(ID,8));
        bridge.receive("collect_probe",10);
        bridge.complete(ID,"cancelled",100000);
        assertEquals(ID+":cancelled",output.get(3));
        bridge.receive("read_card:"+ID,100001);
        bridge.receive("pos_scan:"+ID,100002);
        assertFalse(bridge.claimPayment(ID,100003));
        assertTrue(bridge.claim(ID,100004));
        assertEquals("/account/scan",Reconnect.path("oakgatereader://reconnect/scan"));
    }

    @Test public void collectionIsExclusiveAndTicketBound() {
        bridge.open(output::add);
        bridge.receive("collect_probe",1);
        assertEquals("oakgate-collect-v1",output.get(1));
        byte[] ticket = new byte[81];
        bridge.receive("collect:"+ID+":"+Base64.getEncoder().encodeToString(ticket),2);
        assertNull(bridge.claimCollection(ID,3));
        ticket[16]=4;
        bridge.receive("collect:"+ID+":"+Base64.getEncoder().encodeToString(ticket),4);
        assertFalse(bridge.claim(ID,5));
        assertNull(bridge.claimRefill(ID,5));
        assertArrayEquals(ticket,bridge.claimCollection(ID,6));
        assertNull(bridge.claimCollection(ID,7));
        bridge.receive(RefillTest.PACKET,8);
        bridge.complete(ID,"packet:sealed",100000);
        assertEquals(ID+":packet:sealed",output.get(2));
        assertEquals("/account/receive",Reconnect.path("oakgatereader://reconnect/receive"));
    }

    @Test public void reconnectWaitsForExistingOperations() {
        bridge.open(output::add);
        bridge.receive("read_card:" + ID, 1);
        assertTrue(bridge.hasLiveRequest(2));
        bridge.receive("wallet_probe", 3);
        assertTrue(bridge.claim(ID, 4));
        assertTrue(bridge.hasLiveRequest(5));
        bridge.complete(ID, "cancelled", 6);
        assertFalse(bridge.hasLiveRequest(7));
        bridge.receive(RefillTest.PACKET, 8);
        assertNotNull(bridge.claimRefill(ID, 9));
        bridge.receive("refill_probe", 10);
        assertTrue(bridge.hasLiveRequest(40000));
        assertFalse(bridge.hasLiveRequest(150009));
    }

    @Test public void giftCredentialsOnlyForSend() {
        byte[] type = GiftRequest.MIME.getBytes();
        byte[] raw = new byte[100];
        System.arraycopy("OGG1".getBytes(), 0, raw, 0, 4);
        bridge.open(output::add);
        bridge.receive("read_card:" + ID, 1);
        assertTrue(bridge.claim(ID, 2));
        assertEquals("gift_read:" + Base64.getEncoder().encodeToString(raw),
                bridge.parseRead(1, true, type, raw));
        assertEquals("invalid_card", bridge.parseRead(2, true, type, raw));
        assertEquals("invalid_card", bridge.parseRead(1, true, type, new byte[100]));
        bridge.complete(ID, "cancelled", 3);
        bridge.receive("read_record:" + ID, 4);
        assertTrue(bridge.claim(ID, 5));
        assertEquals("invalid_card", bridge.parseRead(1, true, type, raw));
    }

    @Test public void oneReadPerRequest() {
        bridge.open(output::add);
        assertFalse(bridge.claim(ID, 1));
        bridge.receive("read_card:" + ID, 2);
        assertFalse(bridge.claim("unexpected", 3));
        assertTrue(bridge.claim(ID, 4));
        assertFalse(bridge.claim(ID, 5));
        bridge.complete(ID, "cancelled", 6);
        bridge.complete(ID, "late", 7);
        assertEquals(2, output.size());
        assertEquals(ID + ":cancelled", output.get(1));
    }

    @Test public void lateCancelledAndNavigatedReadsAreDiscarded() {
        bridge.open(output::add);
        for (int i = 0; i < 3; i++) {
            bridge.receive("read_card:" + ID, 0);
            assertTrue(bridge.claim(ID, 10));
            if (i == 1) bridge.receive("cancel:" + ID, 20);
            if (i == 2) bridge.close();
            bridge.complete(ID, "late", i == 0 ? 30_000 : 30);
        }
        assertEquals(1, output.size());
    }

    @Test public void onlySingleBoundedOakGateMimeRecord() {
        byte[] type = "application/vnd.oakgate.card".getBytes();
        for (int size : new int[]{100, 400}) {
            byte[] bytes = new byte[size];
            assertEquals("card_read:" + Base64.getEncoder().encodeToString(bytes),
                    Bridge.parse(1, true, type, bytes));
        }
        assertEquals("invalid_card", Bridge.parse(1, true, type, new byte[401]));
        assertEquals("invalid_card", Bridge.parse(1, true, type, new byte[99]));
        assertEquals("invalid_card", Bridge.parse(1, false, type, new byte[120]));
        assertEquals("invalid_card", Bridge.parse(2, true, type, new byte[120]));
        assertEquals("invalid_card", Bridge.parse(1, true, new byte[0], new byte[120]));
    }

    @Test public void intentCanArriveBeforeRecordCommand() {
        bridge.open(output::add);
        bridge.receive("wallet_probe", 1);
        assertEquals("oakgate-wallet-v3", output.get(1));
        assertTrue(bridge.suspendForIntent(2));
        bridge.receive("read_record:" + ID, 3);
        bridge.receive("read_card:" + ID, 4);
        assertFalse(bridge.claim(ID, 5));
        assertTrue(bridge.resumeAfterIntent(6));
        assertTrue(bridge.claim(ID, 7));
        assertTrue(bridge.isRecord());
        assertFalse(bridge.claim(ID, 8));
    }

    @Test public void expiredNavigationCannotResumeOrLeakIntoNextPage() {
        bridge.open(output::add);
        bridge.receive("read_card:" + ID, 1);
        assertTrue(bridge.suspendForIntent(2));
        assertFalse(bridge.resumeAfterIntent(1802));
        assertFalse(bridge.claim(ID, 1803));
        bridge.open(output::add);
        assertFalse(bridge.claim(ID, 1804));
    }
}
