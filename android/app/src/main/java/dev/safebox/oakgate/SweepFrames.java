package dev.safebox.oakgate;

import java.util.Arrays;

// POS identity is the sender point followed by the number of one-credit receipts.
// Each read returns a big-endian total and offset, then up to 480 encrypted bytes.
final class SweepFrames {
    final int count;
    private final byte[] sender;
    private byte[] data;
    private int next;

    SweepFrames(byte[] identity) {
        if (identity.length != 66 || identity[0] != 4 || identity[65] < 1 || identity[65] > 32)
            throw new IllegalArgumentException();
        sender = Arrays.copyOf(identity,65);
        count = identity[65];
    }

    byte[] append(byte[] frame) {
        if (frame == null || frame.length < 5) throw new IllegalArgumentException();
        int total = (frame[0]&255)*256 + (frame[1]&255);
        int offset = (frame[2]&255)*256 + (frame[3]&255);
        if (total <= 95 || total > 95 + 1025*count || next != offset || offset >= total ||
                frame.length != 4 + Math.min(480,total-offset)) throw new IllegalArgumentException();
        if (data == null) data = new byte[total];
        if (data.length != total) throw new IllegalArgumentException();
        System.arraycopy(frame,4,data,next,frame.length-4);
        next += frame.length-4;
        if (next != total) return null;
        if (data[0] != 'S' || data[1] != count || !Arrays.equals(sender,Arrays.copyOfRange(data,2,67)))
            throw new IllegalArgumentException();
        return data;
    }
}
