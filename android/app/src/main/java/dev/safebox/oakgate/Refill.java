package dev.safebox.oakgate;

import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.interfaces.ECPublicKey;
import java.security.spec.*;
import java.util.Arrays;
import javax.crypto.*;
import javax.crypto.spec.*;

final class Refill {
    final String id;
    final int amount;
    private final String token;

    private Refill(String[] parts) {
        id = parts[1];
        amount = Integer.parseInt(parts[2]);
        token = parts[3];
    }

    static Refill parse(String message) {
        if (message.length() > 8250) return null;
        String[] p = message.split(":", 4);
        if (p.length != 4 || !p[0].equals("refill") ||
                !p[1].matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}") ||
                !p[2].matches("[1-9][0-9]?|100") || p[3].length() > 8192 ||
                !p[3].matches("cashuB[A-Za-z0-9_-]{34,}={0,2}")) return null;
        return new Refill(p);
    }

    static String code(byte[] data, int bytes) throws GeneralSecurityException {
        byte[] hash = MessageDigest.getInstance("SHA-256").digest(data);
        StringBuilder result = new StringBuilder();
        for (int i=0; i<bytes; i++) result.append(String.format("%02X",hash[i]));
        return result.toString();
    }

    private static void coordinate(ByteBuffer output, BigInteger n) {
        byte[] b = n.toByteArray();
        int length = Math.min(b.length, 32);
        output.position(output.position() + 32 - length);
        output.put(b, b.length-length, length);
    }

    // P-256 ECDH, HKDF-SHA256, AES-256-GCM. Each window uses a new receiver key.
    byte[] seal(byte[] receiver, byte[] receipt) throws GeneralSecurityException {
        if (receiver.length != 65 || receiver[0] != 4 || receipt.length != 16)
            throw new InvalidKeyException();
        KeyPairGenerator generator = KeyPairGenerator.getInstance("EC");
        generator.initialize(new ECGenParameterSpec("secp256r1"));
        KeyPair sender = generator.generateKeyPair();
        ECPublicKey pub = (ECPublicKey)sender.getPublic();
        ECPoint point = new ECPoint(new BigInteger(1,Arrays.copyOfRange(receiver,1,33)),
                                    new BigInteger(1,Arrays.copyOfRange(receiver,33,65)));
        PublicKey peer = KeyFactory.getInstance("EC").generatePublic(new ECPublicKeySpec(point,pub.getParams()));
        KeyAgreement agreement = KeyAgreement.getInstance("ECDH");
        agreement.init(sender.getPrivate());
        agreement.doPhase(peer,true);
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(receiver,"HmacSHA256"));
        mac.init(new SecretKeySpec(mac.doFinal(agreement.generateSecret()),"HmacSHA256"));
        mac.update("SmartThing refill v1".getBytes(StandardCharsets.US_ASCII));
        byte[] key = mac.doFinal(new byte[]{1});
        ByteBuffer header = ByteBuffer.allocate(65).put((byte)4);
        coordinate(header,pub.getW().getAffineX());
        coordinate(header,pub.getW().getAffineY());
        Cipher aes = Cipher.getInstance("AES/GCM/NoPadding");
        byte[] iv = new byte[12];
        new SecureRandom().nextBytes(iv);
        aes.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,iv));
        aes.updateAAD(header.array());
        byte[] payload = ByteBuffer.allocate(17+token.length()).put(receipt).put((byte)amount)
            .put(token.getBytes(StandardCharsets.US_ASCII)).array();
        return ByteBuffer.allocate(77+payload.length+16).put(header.array()).put(iv).put(aes.doFinal(payload)).array();
    }
}
