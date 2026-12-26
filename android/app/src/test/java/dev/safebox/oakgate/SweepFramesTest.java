package dev.safebox.oakgate;

import org.junit.Test;
import static org.junit.Assert.*;

public class SweepFramesTest {
    @Test public void assembleAndRejectChangedOrReorderedFrames() {
        byte[] identity=new byte[66];
        identity[0]=4;
        for(int n:new int[]{1,2,32}) {
            identity[65]=(byte)n;
            SweepFrames receiver=new SweepFrames(identity);
            byte[] data=new byte[94+1025*n];
            data[0]='S'; data[1]=(byte)n; data[2]=4;
            for(int i=0;i<data.length;i+=480) {
                byte[] frame=new byte[4+Math.min(480,data.length-i)];
                frame[0]=(byte)(data.length>>8); frame[1]=(byte)data.length;
                frame[2]=(byte)(i>>8); frame[3]=(byte)i;
                System.arraycopy(data,i,frame,4,frame.length-4);
                if(i>0) assertThrows(IllegalArgumentException.class,()->new SweepFrames(identity).append(frame));
                if(i+480<data.length) assertNull(receiver.append(frame));
                else assertArrayEquals(data,receiver.append(frame));
                assertThrows(IllegalArgumentException.class,()->receiver.append(frame));
            }
        }
        byte[] one=new byte[104]; one[1]=100; one[4]='S'; one[5]=32; one[6]=4;
        one[7]=1;
        assertThrows(IllegalArgumentException.class,()->new SweepFrames(identity).append(one));
        identity[65]=33;
        assertThrows(IllegalArgumentException.class,()->new SweepFrames(identity));
    }
}
