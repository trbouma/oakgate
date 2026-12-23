package dev.safebox.oakgate;

import org.junit.Test;
import static org.junit.Assert.*;

public class ReconnectTest {
    private static final String PREFIX = "oakgatereader://reconnect/";
    private static final String ID = "0123456789abcdef0123456789abcdef";

    @Test public void opensOnlyKnownReadPages() {
        assertEquals("/account/send", Reconnect.path(PREFIX+"send"));
        assertEquals("/account/cards/gifts", Reconnect.path(PREFIX+"gifts"));
        assertEquals("/account/send?asset="+ID+ID, Reconnect.path(PREFIX+"asset/"+ID+ID));
        assertEquals("/account/send?payment="+ID, Reconnect.path(PREFIX+"payment/"+ID));
        assertEquals("/account/record-shares/"+ID, Reconnect.path(PREFIX+"record/"+ID));
    }

    @Test public void ignoresInvalidDestinations() {
        assertEquals("", Reconnect.path(null));
        for (String route : new String[]{"https://example.org", "send/confirm", "send?amount=1",
                "payment/"+ID+"#x", "payment/"+ID+"%2f", "payment/short", "record/../send",
                "asset/"+ID, "gifts/fund", "payment/"+ID+"&other=1"})
            assertEquals("", Reconnect.path(PREFIX+route));
        assertEquals("", Reconnect.path("oakgatereader://refill/"+ID));
    }
}
