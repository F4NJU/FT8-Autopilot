package fr.f4nju.ft8pilot;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Arrays;

import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import javax.net.ssl.*;
import org.json.JSONObject;

/** One authenticated request, one reply. Never queue or retry radio commands. */
final class StationLink {
    private static final String ALIAS = "ft8-autopilot-link";
    private final String host, pin, key;
    private final int port;
    private final SSLSocketFactory factory;

    static boolean privateIP(String host) {
        if (!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")) return false;
        String[] parts = host.split("\\.");
        for (String part : parts)
            if (Integer.parseInt(part) > 255 || (part.length() > 1 && part.startsWith("0"))) return false;
        int a = Integer.parseInt(parts[0]), b = Integer.parseInt(parts[1]);
        return a == 10 || (a == 172 && b >= 16 && b <= 31) || (a == 192 && b == 168)
            || (a == 100 && b >= 64 && b < 128);
    }

    StationLink(String text) throws Exception {
        String[] p = text.trim().split("\\|", -1);
        if (p.length != 5 || !p[0].equals("FT8AP1") || !privateIP(p[1]) || !p[2].equals("47836")
            || !p[3].matches("[a-f0-9]{64}") || !p[4].matches("[A-Za-z0-9_-]{43}")) throw new IOException("invalid");
        host = p[1]; port = Integer.parseInt(p[2]); pin = p[3]; key = p[4];
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null, new TrustManager[]{new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            public void checkClientTrusted(X509Certificate[] c, String auth) throws CertificateException {
                throw new CertificateException();
            }
            public void checkServerTrusted(X509Certificate[] c, String auth) throws CertificateException {
                if (c == null || c.length == 0) throw new CertificateException();
                c[0].checkValidity();
                try {
                    byte[] digest = MessageDigest.getInstance("SHA-256").digest(c[0].getPublicKey().getEncoded());
                    if (!hex(digest).equals(pin)) throw new CertificateException("pin");
                } catch (NoSuchAlgorithmException e) { throw new CertificateException(e); }
            }
        }}, null);
        factory = ssl.getSocketFactory();
    }

    static String hex(byte[] bytes) {
        StringBuilder s = new StringBuilder();
        for (byte b : bytes) s.append(Integer.toHexString((b & 255) + 256).substring(1));
        return s.toString();
    }

    String address() { return host; }
    StationLink move(String ip) throws Exception { return new StationLink(encoded(ip, key)); }
    private String encoded(String ip, String secret) { return "FT8AP1|" + ip + "|" + port + "|" + pin + "|" + secret; }

    StationLink pair() throws Exception {
        JSONObject result = send("pair", "", "");
        return new StationLink(encoded(host, result.getString("key")));
    }

    JSONObject send(String action, String value, String context) throws Exception {
        JSONObject req = new JSONObject().put("action", action).put("key", key)
            .put("value", value).put("context", context);
        try (SSLSocket s = (SSLSocket) factory.createSocket()) {
            s.connect(new InetSocketAddress(host, port), 1800);
            s.setSoTimeout(2500);
            s.startHandshake();
            s.getOutputStream().write((req.toString() + "\n").getBytes(StandardCharsets.UTF_8));
            BufferedInputStream in = new BufferedInputStream(s.getInputStream());
            ByteArrayOutputStream data = new ByteArrayOutputStream();
            for (int c; (c = in.read()) != -1 && c != '\n';) {
                if (data.size() >= 65536) throw new IOException("size");
                data.write(c);
            }
            return new JSONObject(data.toString("UTF-8"));
        }
    }

    private static SecretKey secret() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (ks.containsAlias(ALIAS)) return (SecretKey)ks.getKey(ALIAS, null);
        KeyGenerator g = KeyGenerator.getInstance("AES", "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return g.generateKey();
    }
    private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("pilot", Context.MODE_PRIVATE); }

    void save(Context c) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, secret());
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(cipher.getIV());
        out.write(cipher.doFinal(encoded(host, key).getBytes(StandardCharsets.UTF_8)));
        if (!prefs(c).edit().putString("link", Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)).commit())
            throw new IOException("save");
    }

    static StationLink restore(Context c) {
        try {
            String saved = prefs(c).getString("link", null);
            if (saved == null) return null;
            byte[] data = Base64.decode(saved, Base64.NO_WRAP);
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, secret(), new GCMParameterSpec(128, Arrays.copyOf(data, 12)));
            return new StationLink(new String(cipher.doFinal(data, 12, data.length - 12), StandardCharsets.UTF_8));
        } catch (Exception e) { return null; }
    }

    static void forget(Context c) {
        prefs(c).edit().remove("link").apply();
        try {
            KeyStore store = KeyStore.getInstance("AndroidKeyStore");
            store.load(null);
            store.deleteEntry(ALIAS);
        } catch (GeneralSecurityException | IOException ignored) { }
    }
}
