package dev.safebox.oakgate;

import java.util.ArrayList;
import java.util.Base64;
import org.junit.Test;
import static org.junit.Assert.*;

public class BridgeTest {
    private static final String ID = "d205d86f-81d2-4352-9305-7ee35afeaca1";
    private final Bridge bridge = new Bridge();
    private final ArrayList<String> output = new ArrayList<>();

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
}
