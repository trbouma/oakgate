package dev.safebox.oakgate;

import org.junit.Test;
import static org.junit.Assert.*;

public class RefillTest {
    static final String ID = "d205d86f-81d2-4352-9305-7ee35afeaca1";
    static final String PACKET = "refill:"+ID+":100:cashuB"+new String(new char[2000]).replace('\0','A');

    @Test public void bridgeIsBoundToPageAndOperation() {
        Bridge bridge = new Bridge();
        bridge.receive(PACKET,0);
        assertNull(bridge.claimRefill(ID,1));
        bridge.open(reply -> assertFalse(reply.contains("cashu")));
        bridge.receive(PACKET,0);
        assertFalse(bridge.claim(ID,1));
        assertNull(bridge.claimGift(ID,1));
        assertNull(bridge.claimRefill("other",1));
        assertEquals(100,bridge.claimRefill(ID,1).amount);
        assertNull(bridge.claimRefill(ID,1));
        bridge.complete(ID,"stored",2);
        bridge.receive(PACKET,3);
        assertNull(bridge.claimRefill(ID,30003));
        bridge.receive(PACKET,40000);
        bridge.close();
        assertNull(bridge.claimRefill(ID,40001));
    }

    @Test public void invalidAmountsAndTokensAreRejected() {
        for (String bad:new String[]{"0","101","-1","01","10.5"})
            assertNull(Refill.parse(PACKET.replace(":100:",":"+bad+":")));
        assertNull(Refill.parse(PACKET.replace("cashuB","cashuA")));
        assertNull(Refill.parse(PACKET+" "));
        assertNull(Refill.parse(PACKET+PACKET+PACKET+PACKET+PACKET));
    }
}
