package fr.f4nju.ft8pilot;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.*;
import java.io.File;
import java.util.concurrent.*;
import org.json.*;

public final class MainActivity extends Activity {
    Dashboard ui;
    StationLink link;
    private JSONObject state, previous;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final ExecutorService download=Executors.newSingleThreadExecutor();
    private final Runnable tick=()->request("state",state==null?"":state.optString("heartbeat"),"");
    private boolean active,demo,busy,checking,polling;
    private Runnable afterPoll;
    private int epoch;
    private long refreshed;
    private Updates available;
    private File apk;
    private String t(String f,String e){return ui.t(f,e);}
    String version(){
        try{return getPackageManager().getPackageInfo(getPackageName(),0).versionName;}
        catch(Exception e){return "?";}
    }

    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        ui=new Dashboard(this);
        link=StationLink.restore(this);
        ui.connection(link!=null,false,link==null?t("Première connexion","First connection"):t("Connexion…","Connecting…"));
        getSystemService(NotificationManager.class).createNotificationChannel(
            new NotificationChannel("station", "FT8 AutoPilot",NotificationManager.IMPORTANCE_DEFAULT));
        check(false);
    }
    @Override public void onResume(){
        super.onResume();active=true;
        if(!demo && link!=null)main.post(tick);
        if(apk!=null && getPackageManager().canRequestPackageInstalls())offerInstall();
    }
    @Override public void onPause(){
        active=false;afterPoll=null;main.removeCallbacks(tick);super.onPause();
    }
    @Override public void onDestroy(){
        epoch++;io.shutdownNow();download.shutdownNow();super.onDestroy();
    }
    void toast(String body){Toast.makeText(this,body,Toast.LENGTH_LONG).show();}
    void confirm(String title,String message,Runnable yes){
        new AlertDialog.Builder(this).setTitle(title).setMessage(message)
            .setNegativeButton(android.R.string.cancel,null)
            .setPositiveButton(t("Confirmer","Confirm"),(d,n)->yes.run()).show();
    }
    private void alert(String text,int id){
        if(!getSystemService(NotificationManager.class).areNotificationsEnabled())return;
        Notification n=new Notification.Builder(this,"station").setSmallIcon(R.drawable.station)
            .setContentTitle("FT8 AutoPilot").setContentText(text).setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),PendingIntent.FLAG_IMMUTABLE)).build();
        getSystemService(NotificationManager.class).notify(id,n);
    }
    private void changes(JSONObject j){
        if(previous!=null){
            if(j.optInt("logged")>previous.optInt("logged"))alert(t("QSO enregistré  ","QSO logged  ")+j.optString("last"),1);
            if(!j.optString("spot").isEmpty()&&!j.optString("spot").equals(previous.optString("spot")))
                alert("DX  "+j.optString("spot"),2);
            if(previous.optBoolean("armed")&&!j.optBoolean("armed"))alert(t("AutoPilot désarmé","AutoPilot disarmed"),3);
            if("fault".equals(j.optString("safety"))&&!"fault".equals(previous.optString("safety")))
                alert(t("Protection ROS déclenchée","SWR protection triggered"),4);
            if(previous.optBoolean("online")&&!j.optBoolean("online"))alert(t("Liaison WSJT-X perdue","WSJT-X disconnected"),5);
        }
        previous=j;
    }
    void request(String action,String value,String context){
        if(!active||link==null||demo)return;
        if(!"state".equals(action) && (state==null || SystemClock.elapsedRealtime()-refreshed>3500
                || !context.equals(state.optString("context")))){
            toast(t("État modifié, vérifiez la station.","State changed. Check the station."));return;
        }
        if(busy){
            if("state".equals(action)){main.removeCallbacks(tick);main.postDelayed(tick,250);}
            else if(polling&&afterPoll==null){
                // Wait for this read only. Never resend a command or carry it over a disconnect.
                long until=SystemClock.elapsedRealtime()+650;
                afterPoll=()->{
                    if(SystemClock.elapsedRealtime()<until)request(action,value,context);
                    else toast(t("Délai dépassé, réessayez.","Timed out. Please try again."));
                };
            }else toast(t("Liaison occupée, réessayez.","Link busy. Try again."));
            return;
        }
        main.removeCallbacks(tick);
        busy=true;
        StationLink target=link;
        int generation=epoch;
        boolean poll="state".equals(action);
        polling=poll;
        io.execute(()->{
            JSONObject response;
            try{response=target.send(action,value,context);}
            catch(Exception e){response=null;}
            final JSONObject r=response;
            main.post(()->{
                if(generation!=epoch)return;
                busy=polling=false;
                Runnable next=afterPoll;
                afterPoll=null;
                if(!active)return;
                if(r==null||"denied".equals(r.optString("error"))||"offline".equals(r.optString("error"))){
                    if(state!=null)alert(t("Liaison PC perdue. Vérifiez le poste.","PC link lost. Check your radio."),6);
                    state=null;
                    ui.connection(true,false,r!=null&&"denied".equals(r.optString("error"))?
                        t("Accès révoqué. Refaites l’association.","Access revoked. Pair again."):
                        t("PC hors ligne · Nouvel essai…","PC offline · Retrying…"));
                }else if(r.has("error")){
                    if(!poll)toast(t("Commande refusée. Vérifiez le PC et les réglages.","Command refused. Check PC and settings."));
                }else if(poll){
                    state=r;refreshed=SystemClock.elapsedRealtime();
                    changes(r);ui.render(r,false);
                    if(r.optBoolean("armed"))getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                }else if(!"stop".equals(action)){
                    toast(t("Demande transmise. Vérifiez l’état du poste.","Request sent. Check the station status."));
                }
                boolean measuring=state!=null&&state.optJSONObject("operation")!=null&&state.optJSONObject("operation").optBoolean("busy");
                main.postDelayed(tick,poll?(state==null?1800:measuring?250:950):120);
                if(next!=null&&poll&&r!=null&&!r.has("error"))next.run();
            });
        });
    }

    void openQr(){
        if(busy)return;
        startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*")
            .addCategory(Intent.CATEGORY_OPENABLE),10);
    }

    void scan(){
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){
            requestPermissions(new String[]{Manifest.permission.CAMERA},7);return;
        }
        startActivityForResult(new Intent(this,ScanActivity.class),8);
    }
    @Override public void onRequestPermissionsResult(int r,String[] p,int[] result){
        super.onRequestPermissionsResult(r,p,result);
        if(r==7 && result.length>0&&result[0]==PackageManager.PERMISSION_GRANTED)scan();
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(result!=RESULT_OK||data==null)return;
        if(request==10&&data.getData()!=null){
            final Uri uri=data.getData();
            io.execute(()->{
                try{
                    String content=ScanActivity.decodeImage(getContentResolver(),uri);
                    main.post(()->{if(!isDestroyed()&&link==null)connect(content,true);});
                }catch(Exception e){main.post(()->toast(t("QR code illisible.","Cannot read QR code.")));}
            });
            return;
        }
        if(request!=8)return;
        connect(data.getStringExtra("qr"),true);
    }
    void connect(String input,boolean pairing){
        if(busy||demo)return;
        final StationLink old=link;
        int seq=++epoch;
        main.removeCallbacks(tick);busy=true;
        ui.pair.setEnabled(false);ui.demo.setEnabled(false);
        ui.link.setText(t("Vérification de la station…","Checking station…"));
        io.execute(()->{
            StationLink target=null;
            try{
                StationLink candidate=pairing?new StationLink(input).pair():old.move(input.trim());
                // The pairing code is single-use. Keep the token even if the first poll fails.
                if(!pairing && !candidate.send("state","","").has("version"))throw new IllegalStateException();
                candidate.save(this);target=candidate;
            }catch(Exception ignored){}
            final StationLink connected=target;
            main.post(()->{
                if(seq!=epoch)return;
                busy=false;
                ui.pair.setEnabled(true);ui.demo.setEnabled(true);
                if(connected!=null){
                    link=connected;previous=state=null;
                    ui.connection(true,false,t("Station associée","Station paired"));
                    if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=0)
                        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},9);
                }else ui.link.setText(t("Échec. Vérifiez le réseau, le QR code et le pare-feu.","Failed. Check network, QR code and firewall."));
                if(active&&link!=null)main.post(tick);
            });
        });
    }
    void move(){
        if(link==null||busy||armed())return;
        EditText input=new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_PHONE);input.setText(link.address());
        new AlertDialog.Builder(this).setTitle(t("Adresse privée du PC","Private PC address")).setView(input)
            .setPositiveButton("OK",(d,i)->connect(input.getText().toString(),false))
            .setNegativeButton(android.R.string.cancel,null).show();
    }
    void forget(){
        if(demo){demo=false;state=null;ui.connection(false,false,t("Première connexion","First connection"));return;}
        if(armed()){toast(t("Désarmez d’abord.","Disarm first."));return;}
        confirm(t("Oublier la station ?","Forget station?"),
            t("Révoquez aussi ce téléphone sur le PC avant de refaire l’association.","Revoke this phone on the PC before pairing again."),()->{
                epoch++;busy=polling=false;afterPoll=null;main.removeCallbacks(tick);StationLink.forget(this);
                link=null;state=previous=null;ui.connection(false,false,t("Station oubliée","Station forgotten"));
            });
    }
    boolean armed(){return state!=null&&state.optBoolean("armed");}
    void priority(String call){
        if(state==null)return;
        String context=state.optString("context");
        new AlertDialog.Builder(this).setTitle(call)
            .setPositiveButton(t("Modifier la priorité","Toggle priority"),(d,n)->request("priority",call,context))
            .setNegativeButton(android.R.string.cancel,null)
            .setNeutralButton(t("Ignorer ","Ignore ")+state.optInt("ignoreMinutes")+" min",(d,n)->request("ignore",call,context)).show();
    }
    void action(String key){
        if(state==null)return;
        if(!demo&&"stop".equals(key)){emergency();return;}
        if(!demo&&SystemClock.elapsedRealtime()-refreshed>3500){toast(t("État trop ancien.","Stale station state."));return;}
        StationControls controls=new StationControls(this,state);
        if("swr".equals(key)){controls.swr();return;}
        if("qsy".equals(key)){controls.bands();return;}
        if("rotation".equals(key)&&state.has("plan")){controls.plan();return;}
        if(demo)return;
        if("filters".equals(key)){controls.filters();return;}
        String context=state.optString("context");
        if("arm".equals(key)){
            String band=state.optString("start");
            String details=state.optString("call")+"   "+state.optString("frequency")+"\n"+
                t("Départ","Start")+"   "+ui.label(band)+"    "+ui.label(state.optString("traffic"))+"    "+
                ui.label(state.optString("rotation"));
            confirm(t("Armer la station ?","Arm station?"),details+"\n\n"+
                t("Un changement de bande et des émissions automatiques sont possibles. Surveillez le poste. Si la liaison est perdue pendant 8 s, le PC demande l’arrêt TX.",
                  "Band changes and automatic transmissions may follow. Monitor your rig. After 8 s without a link, the PC requests a TX halt."),
                ()->request("arm",band,context));return;
        }
        if("after".equals(key)){
            request("after",state.optBoolean("after")?"off":"on",context);return;
        }
        JSONArray values;
        if("band".equals(key)){
            values=new JSONArray().put("");
            JSONArray bands=state.optJSONArray("bands");
            for(int i=0;bands!=null&&i<bands.length();i++)values.put(bands.optString(i));
        }else if("priority".equals(key)){
            values=state.optJSONArray("priorities");
            if(values==null||values.length()==0){toast(t("Touchez un décodage pour donner la priorité.","Tap a decode to set a priority."));return;}
        }else if("traffic".equals(key))values=new JSONArray(java.util.Arrays.asList("off","cq","mix","alternate"));
        else if("rotation".equals(key))values=new JSONArray(java.util.Arrays.asList("manual","auto","timed","both"));
        else values=new JSONArray(java.util.Arrays.asList("start","pause","stop"));
        String[] labels=new String[values.length()];
        for(int i=0;i<labels.length;i++)labels[i]=ui.label(values.optString(i));
        new AlertDialog.Builder(this).setTitle(ui.controls.get(key).getText()).setItems(labels,(d,i)->{
            String v=values.optString(i);
            if("priority".equals(key)){priority(v);return;}
            if("band".equals(key)){request(key,v,context);return;}
            confirm(labels[i],t("Appliquer à la station avec les réglages du PC ?","Apply to this station using the PC settings?"),
                ()->request(key,v,context));
        }).show();
    }

    private void emergency(){
        afterPoll=null;
        StationLink target=link;
        new Thread(()->{
            boolean ok=false;
            try{ok=target.send("stop","","").optBoolean("accepted");}catch(Exception ignored){}
            final boolean sent=ok;
            main.post(()->toast(sent?t("Arrêt demandé. Vérifiez le retour RX.","Stop requested. Check RX."):
                t("Arrêt non confirmé. Vérifiez le poste !","Stop unconfirmed. Check your rig!")));
        },"halt").start();
    }

    void demo(){
        demo=true;
        ui.connection(false,true,"");
        try{
            JSONObject j=new JSONObject().put("call","F1ABC").put("frequency","14.074000 MHz").put("band","20m")
                .put("tx","RX").put("mode","FT8").put("ap1","260818-AP1-CQ1-R1").put("online",true)
                .put("power",0).put("swr",1.3).put("alc",0.17).put("station","DL1ABC").put("detail","Germany / DL / 543 km")
                .put("stage","REPORT").put("logged",8).put("last","EA3XYZ").put("traffic","mix")
                .put("rotation","auto").put("start","20m").put("next","17m").put("dx","stop");
            JSONArray list=new JSONArray();
            for(int i=0;i<24;i++)list.put(new JSONArray().put("14:16:00").put(i*11%31-23).put(420+i*89)
                .put(new String[]{"CQ EA3XYZ JN11","F1ABC DL1ABC -09","CQ ON4XYZ JO20","W1ABC G0XYZ R-12"}[i%4]));
            j.put("bands",new JSONArray(java.util.Arrays.asList("160m","80m","40m","30m","20m","17m","15m","12m","10m","6m")))
                .put("plan",new JSONObject().put("auto",new JSONArray(java.util.Arrays.asList("20m","15m")))
                    .put("timed",new JSONArray(java.util.Arrays.asList("40m","30m"))).put("minutes",15))
                .put("limit",2).put("rig","FTX-1").put("protection",true);
            state=j.put("decodes",list);ui.render(state,true);
        }catch(JSONException ignored){}
    }

    void check(boolean manual){
        if(checking)return;
        if(available!=null){getUpdate();return;}
        checking=true;
        download.execute(()->{
            try{
                Updates found=Updates.check(this);
                main.post(()->{
                    checking=false;
                    available=found;
                    if(found!=null){
                        ui.updates.setText(t("Mettre à jour","Update")+"   v"+found.version);
                        ui.updates.setTextColor(Dashboard.LIME);
                        if(manual&&active)getUpdate();
                        else if(active)toast(t("Mise à jour disponible","Update available")+"  v"+found.version);
                    }else if(manual)toast(t("Aucune mise à jour Android disponible.","No Android update available."));
                });
            }catch(Exception e){main.post(()->{checking=false;if(manual)toast(t("GitHub indisponible.","GitHub unavailable."));});}
        });
    }
    private void getUpdate(){
        if(armed()){toast(t("Désarmez avant la mise à jour.","Disarm before updating."));return;}
        confirm("FT8 AutoPilot v"+available.version,t("Télécharger et vérifier cette version ?","Download and verify this version?"),()->{
            ui.updates.setEnabled(false);
            download.execute(()->{
                try{
                    File file=available.download(this);
                    main.post(()->{apk=file;ui.updates.setEnabled(true);if(active)offerInstall();});
                }catch(Exception ex){main.post(()->{ui.updates.setEnabled(true);toast(t("Échec du téléchargement ou de la vérification.","Download or verification failed."));});}
            });
        });
    }
    private void offerInstall(){
        if(armed())return;
        if(!getPackageManager().canRequestPackageInstalls()){
            startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+getPackageName())));return;
        }
        File ready=apk;apk=null;
        if(ready==null||available==null)return;
        confirm("FT8 AutoPilot v"+available.version,t("Signature vérifiée. Installer maintenant ?","Signature verified. Install now?"),()->{
            if(armed())return;
            download.execute(()->{
                try{available.install(this,ready);}
                catch(Exception e){main.post(()->toast(t("Installation impossible.","Installation failed.")));}
            });
        });
    }
}
