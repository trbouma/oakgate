package dev.safebox.oakgate;

import java.nio.ByteBuffer;
import org.junit.Test;
import static org.junit.Assert.*;

public class PosRequestTest {
    @Test public void matchesCanonicalSmartThingQrAndRejectsStaleOrChangedPackets() {
        byte[] packet = new byte[20];
        for (int i=0;i<16;i++) packet[i]=(byte)(i*17);
        ByteBuffer.wrap(packet).putInt(16,2000000000);
        PosRequest request=PosRequest.parse(packet,1999999700);
        assertNotNull(request);
        assertEquals("creqAqGFhAWFkdUNsZWFyIGNyZWRpdCB0cmFuc2ZlcmFpeCAwMDExMjIzMzQ0NTU2Njc3ODg5OWFhYmJjY2RkZWVmZmFtgXgfaHR0cHM6Ly9icmF6aWwtbWludC5zYWZlYm94LmRldmFz9WF0gaNhYXhzbnByb2ZpbGUxcXFzMmFmcnl5dnFybGhjNmpmeGN6eDN3OHY2dWdlNmd2MHBxbWRkY3BjdDYzajczNmVoNWwzZ3ByZm1oeHVlNjl1aGh4dXI0d2ZreGptbjk5ZWVremVuOXZmaGhzdG55djRtcWNmdDU0ZGFngYJhbmIxN2F0ZW5vc3RyYXV0Y211LTAwODA1N2YxMDQ3OTM4M2ZibXD0",request.code);
        assertEquals("FCA2F6E5",request.match);
        assertTrue(request.same(PosRequest.parse(packet,1999999999)));
        assertNull(PosRequest.parse(null,1999999999));
        assertNull(PosRequest.parse(new byte[19],1999999999));
        assertNull(PosRequest.parse(new byte[21],1999999999));
        assertNull(PosRequest.parse(packet,2000000000));
        assertNull(PosRequest.parse(packet,1999999699));
        packet[1]++;
        assertFalse(request.same(PosRequest.parse(packet,1999999999)));
    }
}
