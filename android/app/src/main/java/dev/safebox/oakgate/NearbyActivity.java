package dev.safebox.oakgate;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.bluetooth.*;
import android.bluetooth.le.*;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.security.*;
import java.util.*;

@SuppressLint("MissingPermission") // Scan and connect both checked before start. Handle revocation on each call.
public final class NearbyActivity extends Activity {
    private static UUID uuid(int n) {
        return UUID.fromString("6bb36f70-2d45-464a-b3b7-33291d7bb95" + n);
    }
    private static final String[] PERMISSIONS = {Manifest.permission.BLUETOOTH_SCAN,Manifest.permission.BLUETOOTH_CONNECT};
    private final Handler ui = new Handler(Looper.getMainLooper());
    private TextView title, detail;
    private Button confirm, cancel;
    private String id;
    private Refill refill;
    private BluetoothLeScanner scanner;
    private BluetoothGatt link;
    private BluetoothGattCharacteristic upload, status;
    private byte[] packet;
    private final byte[] receipt = new byte[16];
    private int offset;
    private boolean sent, done;
    private long start;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        Intent intent = getIntent();
        if (state != null || !Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData()==null ||
                !intent.getData().toString().matches("oakgatereader://refill/[a-f0-9-]{36}")) {
            finish();
            return;
        }
        id = intent.getData().getLastPathSegment();
        NfcSheet.show(this);
        title = findViewById(R.id.prompt);
        detail = findViewById(R.id.detail);
        confirm = findViewById(R.id.confirm);
        cancel = findViewById(R.id.cancel);
        cancel.setOnClickListener(v -> finish());
        title.setText("SmartThing top up");
        detail.setText("Connecting to OakGate…");
        start = SystemClock.elapsedRealtime();
        claim();
    }

    private void claim() {
        long now = SystemClock.elapsedRealtime();
        refill = Bridge.INSTANCE.claimRefill(id,now);
        if (refill==null) {
            if (now-start<4000) ui.postDelayed(this::claim,60);
            else finish();
            return;
        }
        ui.postDelayed(() -> end(false,"Bluetooth timed out."),120000);
        if (Build.VERSION.SDK_INT<31) end(false,"This pilot requires Android 12 or newer.");
        else if (!allowed()) requestPermissions(PERMISSIONS,1);
        else scan();
    }

    private boolean allowed() {
        for (String p:PERMISSIONS) if (checkSelfPermission(p)!=PackageManager.PERMISSION_GRANTED) return false;
        return true;
    }

    @Override public void onRequestPermissionsResult(int request,String[] names,int[] grants) {
        super.onRequestPermissionsResult(request,names,grants);
        if (done) return;
        if (allowed()) scan();
        else end(false,"Nearby devices permission is required.");
    }

    private void scan() {
        detail.setText("Tap Top up on SmartThing. Keep both screens open.");
        try {
            BluetoothAdapter adapter = getSystemService(BluetoothManager.class).getAdapter();
            if (adapter==null || (scanner=adapter.getBluetoothLeScanner())==null) {
                end(false,"Turn on Bluetooth and try again.");
                return;
            }
            scanner.startScan(Collections.singletonList(new ScanFilter.Builder()
                    .setServiceUuid(new ParcelUuid(uuid(0))).build()),
                    new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(),scanCallback);
            ui.postDelayed(() -> { if (link==null) end(false,"No SmartThing found."); },20000);
        } catch (RuntimeException e) { end(false,"Bluetooth unavailable."); }
    }

    private final ScanCallback scanCallback = new ScanCallback() {
        @Override public void onScanFailed(int error) { ui.post(() -> end(false,"Scan failed.")); }
        @Override public void onScanResult(int type,ScanResult result) {
            ui.post(() -> {
                if (done || link!=null) return;
                try {
                    scanner.stopScan(this);
                    scanner=null;
                    link=result.getDevice().connectGatt(NearbyActivity.this,false,callback,BluetoothDevice.TRANSPORT_LE);
                    if (link==null) end(false,"Connection failed.");
                } catch (RuntimeException e) { end(false,"Bluetooth unavailable."); }
            });
        }
    };

    private void operation(BluetoothGatt g, int result, Runnable next) {
        ui.post(() -> {
            if (done || link!=g) return;
            try {
                if (result!=BluetoothGatt.GATT_SUCCESS) end(false,"Bluetooth transfer interrupted.");
                else next.run();
            } catch (RuntimeException e) { end(false,"Bluetooth unavailable."); }
        });
    }

    private final BluetoothGattCallback callback = new BluetoothGattCallback() {
        @Override public void onConnectionStateChange(BluetoothGatt g,int result,int state) {
            operation(g,result,() -> {
                if (state!=BluetoothProfile.STATE_CONNECTED || !g.discoverServices()) end(false,"Device disconnected.");
            });
        }
        @Override public void onServicesDiscovered(BluetoothGatt g,int result) {
            operation(g,result,() -> {
                BluetoothGattService svc=g.getService(uuid(0));
                if (svc==null || (upload=svc.getCharacteristic(uuid(2)))==null ||
                        (status=svc.getCharacteristic(uuid(3)))==null || !g.readCharacteristic(svc.getCharacteristic(uuid(1))))
                    end(false,"Unexpected Bluetooth service.");
            });
        }
        @Override public void onCharacteristicRead(BluetoothGatt g,BluetoothGattCharacteristic c,int result) {
            read(g,c,c.getValue(),result);
        }
        @Override public void onCharacteristicRead(BluetoothGatt g,BluetoothGattCharacteristic c,byte[] value,int result) {
            read(g,c,value,result);
        }
        @Override public void onCharacteristicWrite(BluetoothGatt g,BluetoothGattCharacteristic c,int result) {
            operation(g,result,() -> {
                if (!sent || c!=upload) return;
                if (offset<packet.length) {
                    int begin=offset;
                    offset=Math.min(offset+20,packet.length);
                    write(Arrays.copyOfRange(packet,begin,offset));
                } else poll();
            });
        }
    };

    private void read(BluetoothGatt g,BluetoothGattCharacteristic c,byte[] value,int result) {
        operation(g,result,() -> {
            if (sent && c==status) {
                if (MessageDigest.isEqual(receipt,value)) end(true,"SmartThing saved the token. Do not spend this copy again.");
                else ui.postDelayed(this::poll,500);
            } else if (!sent && uuid(1).equals(c.getUuid()) && value!=null && value.length==65) {
                try {
                    new SecureRandom().nextBytes(receipt);
                    packet=refill.seal(value,receipt);
                    title.setText("Check SmartThing");
                    detail.setText("Only send if all 16 characters match the device.\n\n"+Refill.code(value,8)+
                            "\n\n"+refill.amount+" Inference Credits · Clear Brazil");
                    confirm.setText("Codes match · Send");
                    confirm.setVisibility(View.VISIBLE);
                    confirm.setOnClickListener(v -> transmit());
                } catch (GeneralSecurityException e) { end(false,"Invalid device key."); }
            } else end(false,"Invalid device response.");
        });
    }

    private void transmit() {
        if (done || sent) return;
        try {
            title.setText("Confirm on SmartThing");
            detail.setText("Accept only if the amount and receipt match.\n\n"+refill.amount+
                    " credits · "+Refill.code(receipt,4)+"\n\nKeep both screens open.");
            confirm.setVisibility(View.GONE);
            sent=true;
            write(new byte[]{(byte)(packet.length>>8),(byte)packet.length});
        } catch (GeneralSecurityException e) { end(false,"Could not verify receipt."); }
    }

    private void write(byte[] data) {
        try {
            upload.setWriteType(BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT);
            if (upload.setValue(data) && link.writeCharacteristic(upload)) return;
        } catch (RuntimeException ignored) {}
        end(false,"Transfer interrupted.");
    }

    private void poll() {
        if (done) return;
        try { if (link.readCharacteristic(status)) return; }
        catch (RuntimeException ignored) {}
        end(false,"Receipt unavailable.");
    }

    private void end(boolean saved,String message) {
        if (done) return;
        done=true;
        ui.removeCallbacksAndMessages(null);
        try { if (scanner!=null) scanner.stopScan(scanCallback); } catch (RuntimeException ignored) {}
        try { if (link!=null) link.close(); } catch (RuntimeException ignored) {}
        if (refill!=null) Bridge.INSTANCE.complete(id,saved?"stored":"unknown",SystemClock.elapsedRealtime());
        refill=null;
        packet=null;
        title.setText(saved?"Token saved":sent?"Check SmartThing":"Not sent");
        detail.setText(message+(!saved && sent?" Verify the balance before using this token again.":""));
        confirm.setVisibility(View.GONE);
        cancel.setText("Close");
    }

    @Override public void onDestroy() {
        if (title!=null) end(false,"Transfer closed.");
        super.onDestroy();
    }
}
