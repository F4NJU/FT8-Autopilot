package fr.f4nju.ft8pilot;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import java.io.InputStream;
import android.content.ContentResolver;
import android.net.Uri;
import android.hardware.Camera;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

@SuppressWarnings("deprecation")
public final class ScanActivity extends Activity implements SurfaceHolder.Callback, Camera.PreviewCallback {
    private Camera camera;
    private SurfaceView surface;
    private boolean running;
    private final QRCodeReader reader = new QRCodeReader();

    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        FrameLayout root=new FrameLayout(this);
        surface=new SurfaceView(this);
        root.addView(surface);
        TextView hint=new TextView(this);
        hint.setText("fr".equals(java.util.Locale.getDefault().getLanguage())?
            "Cadrez le QR code du PC":"Point the camera at the PC’s QR code");
        hint.setTextColor(Color.WHITE);
        hint.setGravity(Gravity.CENTER);
        hint.setTextSize(17);
        hint.setPadding(18,70,18,40);
        hint.setBackgroundColor(0xCC10141C);
        root.addView(hint,new FrameLayout.LayoutParams(-1,-2,Gravity.TOP));
        surface.getHolder().addCallback(this);
        setContentView(root);
    }

    static String decodeImage(ContentResolver resolver,Uri uri) throws Exception {
        BitmapFactory.Options options=new BitmapFactory.Options();
        options.inJustDecodeBounds=true;
        try(InputStream in=resolver.openInputStream(uri)){BitmapFactory.decodeStream(in,null,options);}
        if(options.outWidth<=0||options.outHeight<=0||options.outWidth>16000||options.outHeight>16000)
            throw new IllegalArgumentException();
        options.inJustDecodeBounds=false;
        options.inSampleSize=1;
        while(Math.max(options.outWidth,options.outHeight)/options.inSampleSize>1600)options.inSampleSize*=2;
        Bitmap image;
        try(InputStream in=resolver.openInputStream(uri)){image=BitmapFactory.decodeStream(in,null,options);}
        if(image==null)throw new IllegalArgumentException();
        int w=image.getWidth(),h=image.getHeight();
        int[] pixels=new int[w*h];
        image.getPixels(pixels,0,w,0,0,w,h);
        image.recycle();
        RGBLuminanceSource src=new RGBLuminanceSource(w,h,pixels);
        return new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(src))).getText();
    }

    private void start() {
        if(!running || camera!=null || !surface.getHolder().getSurface().isValid())return;
        try {
            camera=Camera.open();
            Camera.Parameters params=camera.getParameters();
            if(params.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE))
                params.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            for(Camera.Size size:params.getSupportedPreviewSizes()){
                if(size.width==1280 && size.height==720)params.setPreviewSize(1280,720);
            }
            camera.setParameters(params);
            camera.setDisplayOrientation(90);
            camera.setPreviewDisplay(surface.getHolder());
            camera.startPreview();
            camera.setOneShotPreviewCallback(this);
        }catch(Exception e){stop();finish();}
    }
    private void stop(){
        if(camera!=null){camera.setPreviewCallback(null);camera.release();camera=null;}
    }
    public void surfaceCreated(SurfaceHolder h){start();}
    public void surfaceChanged(SurfaceHolder h,int f,int w,int v){}
    public void surfaceDestroyed(SurfaceHolder h){stop();}
    @Override protected void onResume(){super.onResume();running=true;start();}
    @Override protected void onPause(){running=false;stop();super.onPause();}
    public void onPreviewFrame(byte[] frame,Camera c){
        if(c!=camera || c==null)return;
        Camera.Size s=c.getParameters().getPreviewSize();
        try{
            PlanarYUVLuminanceSource src=new PlanarYUVLuminanceSource(frame,s.width,s.height,0,0,s.width,s.height,false);
            String data=reader.decode(new BinaryBitmap(new HybridBinarizer(src))).getText();
            if(data.startsWith("FT8AP1|")){
                setResult(RESULT_OK,new Intent().putExtra("qr",data));
                finish();
                return;
            }
        }catch(ReaderException | RuntimeException ignored){}finally{reader.reset();}
        surface.postDelayed(()->{if(camera==c)c.setOneShotPreviewCallback(this);},150);
    }
}
