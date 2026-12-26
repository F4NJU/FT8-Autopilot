package fr.f4nju.ft8pilot;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.os.Build;

import java.io.*;
import java.net.*;
import java.security.*;
import java.util.Arrays;
import org.json.*;

final class Updates {
    static final String APK = "FT8-AutoPilot-Android.apk";
    static final String WEB = "https://github.com/F4NJU/FT8-Autopilot/releases/";
    static final String LATEST = "https://api.github.com/repos/F4NJU/FT8-Autopilot/releases/latest";
    final String version, url, hash;
    Updates(String version, String url, String hash) { this.version=version; this.url=url; this.hash=hash; }

    private static InputStream open(String url) throws Exception {
        HttpURLConnection conn = (HttpURLConnection)new URL(url).openConnection();
        conn.setConnectTimeout(7000);
        conn.setReadTimeout(18000);
        conn.setRequestProperty("User-Agent","FT8-AutoPilot-Android");
        if (conn.getResponseCode()!=200 || !"https".equals(conn.getURL().getProtocol())) throw new IOException("HTTP");
        return conn.getInputStream();
    }
    private static String text(String url) throws Exception {
        try(InputStream in=open(url); ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buf=new byte[8192];
            for(int n;(n=in.read(buf))!=-1;){
                if(out.size()+n>1000000) throw new IOException("size");
                out.write(buf,0,n);
            }
            return out.toString("UTF-8");
        }
    }

    static int code(String name){
        if(!name.matches("[0-9]{1,3}\\.[0-9]{1,3}\\.[0-9]{1,3}"))return -1;
        String[] parts=name.split("\\.");
        return Integer.parseInt(parts[0])*1000000+Integer.parseInt(parts[1])*1000+Integer.parseInt(parts[2]);
    }

    static Updates check(Context c) throws Exception {
        JSONObject data=new JSONObject(text(LATEST));
        String tag=data.getString("tag_name");
        if(data.optBoolean("draft")||data.optBoolean("prerelease")||!tag.startsWith("v"))return null;
        String version=tag.substring(1);
        if(code(version)<=c.getPackageManager().getPackageInfo(c.getPackageName(),0).versionCode)return null;
        JSONArray assets=data.getJSONArray("assets");
        for(int i=0;i<assets.length();i++){
            JSONObject a=assets.getJSONObject(i);
            if(!APK.equals(a.getString("name")))continue;
            String url=WEB+"download/"+tag+"/"+APK;
            if(!url.equals(a.getString("browser_download_url")))throw new SecurityException();
            String digest=a.optString("digest");
            if(!digest.matches("sha256:[a-f0-9]{64}"))throw new SecurityException();
            return new Updates(version,url,digest.substring(7));
        }
        return null;
    }

    File download(Context c) throws Exception {
        File apk=File.createTempFile("update-", ".apk", c.getCacheDir());
        try {
            MessageDigest sha=MessageDigest.getInstance("SHA-256");
            try(InputStream input=open(url); FileOutputStream out=new FileOutputStream(apk)){
                byte[] buf=new byte[32768];
                int size=0;
                for(int n;(n=input.read(buf))!=-1;){
                    if((size+=n)>32*1024*1024)throw new IOException("size");
                    sha.update(buf,0,n);
                    out.write(buf,0,n);
                }
            }
            if(!hash.equals(StationLink.hex(sha.digest())))throw new SecurityException();
            verifyPackage(c,apk);
            return apk;
        }catch(Exception e){apk.delete();throw e;}
    }

    void verifyPackage(Context c,File apk) throws Exception {
        PackageManager pm=c.getPackageManager();
        PackageInfo installed=pm.getPackageInfo(c.getPackageName(),PackageManager.GET_SIGNATURES);
        PackageInfo next=pm.getPackageArchiveInfo(apk.getAbsolutePath(),PackageManager.GET_SIGNATURES);
        if(next==null||!c.getPackageName().equals(next.packageName)||!version.equals(next.versionName)
            ||next.versionCode!=code(version)||next.versionCode<=installed.versionCode
            ||installed.signatures==null||installed.signatures.length==0
            ||!Arrays.equals(installed.signatures,next.signatures))throw new SecurityException();
    }

    void install(Context c,File apk) throws Exception {
        verifyPackage(c,apk);
        PackageInstaller installer=c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params=new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(c.getPackageName());
        int id=installer.createSession(params);
        try(PackageInstaller.Session session=installer.openSession(id)){
            try(InputStream in=new FileInputStream(apk); OutputStream out=session.openWrite("base.apk",0,apk.length())){
                byte[] buf=new byte[32768];
                for(int n;(n=in.read(buf))!=-1;)out.write(buf,0,n);
                session.fsync(out);
            }
            int flags=PendingIntent.FLAG_UPDATE_CURRENT;
            if(Build.VERSION.SDK_INT>=31)flags|=PendingIntent.FLAG_MUTABLE;
            Intent result=new Intent(c,InstallResult.class);
            session.commit(PendingIntent.getBroadcast(c,id,result,flags).getIntentSender());
        }catch(Exception e){installer.abandonSession(id);throw e;}
        finally{apk.delete();}
    }
}
