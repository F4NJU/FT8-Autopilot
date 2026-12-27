package fr.f4nju.ft8pilot;

import android.app.*;
import android.content.Context;
import android.content.Intent;
import android.os.*;
import java.util.Locale;
import java.util.concurrent.*;
import org.json.JSONObject;

/** Explicit, read-only watch. Never sends a control heartbeat, even while the screen is off. */
public final class StationWatch extends Service {
    static boolean running;
    static volatile boolean visible;
    private static JSONObject previous;
    private static boolean disconnected;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ScheduledExecutorService io=Executors.newSingleThreadScheduledExecutor();
    private boolean closed;
    private StationLink link;

    private static String t(String fr,String en){
        return "fr".equals(Locale.getDefault().getLanguage())?fr:en;
    }
    private static Notification.Builder notification(Context c,String channel,String body){
        PendingIntent open=PendingIntent.getActivity(c,0,new Intent(c,MainActivity.class)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(c,channel).setSmallIcon(R.drawable.station)
            .setContentTitle("FT8 AutoPilot").setContentText(body).setContentIntent(open)
            .setVisibility(Notification.VISIBILITY_PRIVATE);
    }
    private static void alert(Context c,int id,String body){
        NotificationManager manager=c.getSystemService(NotificationManager.class);
        if(manager.areNotificationsEnabled())
            manager.notify(id,notification(c,"station",body).setAutoCancel(true).build());
    }
    static void reset(){
        previous=null;
        disconnected=false;
    }
    static void lost(Context c){
        if(previous!=null&&!disconnected)
            alert(c,6,t("Liaison PC perdue. Vérifiez le poste.","PC link lost. Check your radio."));
        disconnected=true;
    }
    static void update(Context c,JSONObject j){
        disconnected=false;
        if(previous!=null){
            if(j.optInt("logged")>previous.optInt("logged"))
                alert(c,1,t("QSO enregistré  ","QSO logged  ")+j.optString("last"));
            if(!j.optString("spot").isEmpty()&&!j.optString("spot").equals(previous.optString("spot")))
                alert(c,2,"DX  "+j.optString("spot"));
            if(previous.optBoolean("armed")&&!j.optBoolean("armed"))
                alert(c,3,t("AutoPilot désarmé","AutoPilot disarmed"));
            if("fault".equals(j.optString("safety"))&&!"fault".equals(previous.optString("safety")))
                alert(c,4,t("Protection ROS déclenchée","SWR protection triggered"));
            if(previous.optBoolean("online")&&!j.optBoolean("online"))
                alert(c,5,t("Liaison WSJT-X perdue","WSJT-X disconnected"));
            if(j.optBoolean("pttUnknown")&&!previous.optBoolean("pttUnknown"))
                alert(c,7,t("Retour en RX non confirmé. Vérifiez le poste.","RX not confirmed. Check the radio."));
        }
        previous=j;
    }
    @Override public IBinder onBind(Intent intent){return null;}
    @Override public int onStartCommand(Intent intent,int flags,int id){
        if(intent==null||"stop".equals(intent.getAction())){stopSelf();return START_NOT_STICKY;}
        if(running)return START_NOT_STICKY;
        getSystemService(NotificationManager.class).createNotificationChannel(
            new NotificationChannel("watch",t("Veille","Monitoring"),NotificationManager.IMPORTANCE_LOW));
        PendingIntent stop=PendingIntent.getService(this,0,new Intent(this,StationWatch.class)
            .setAction("stop"),PendingIntent.FLAG_IMMUTABLE);
        startForeground(40,notification(this,"watch",t("Veille en lecture seule","Read-only monitoring"))
            .setOngoing(true).addAction(new Notification.Action.Builder(R.drawable.station,
                t("Arrêter la veille","Stop monitoring"),stop).build()).build());
        link=StationLink.restore(this);
        if(link==null){stopSelf();return START_NOT_STICKY;}
        running=true;
        io.scheduleWithFixedDelay(this::poll,0,4,TimeUnit.SECONDS);
        return START_NOT_STICKY;
    }
    private void poll(){
        if(visible)return;
        try{
            JSONObject response=link.send("watch","","");
            main.post(()->{
                if(closed||visible)return;
                if(response.has("online"))update(this,response);
                else{
                    lost(this);
                    if("denied".equals(response.optString("error")))stopSelf();
                }
            });
        }catch(Exception e){
            main.post(()->{if(!closed&&!visible)lost(this);});
        }
    }
    @Override public void onDestroy(){
        closed=true;
        running=false;
        io.shutdownNow();
        super.onDestroy();
    }
}
