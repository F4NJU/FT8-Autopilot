package fr.f4nju.ft8pilot;

import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.view.*;
import android.widget.*;
import android.os.Build;
import org.json.*;
import java.util.*;

final class Dashboard {
    static final int BG=0xff10141c, PANEL=0xff1b2432, INK=0xffe6edf6, SOFT=0xffa4b7ce, LIME=0xffccf866,
        MINT=0xff61e2c5, AMBER=0xffffc274, RED=0xffff7787, TILE=0xff283547;
    final MainActivity a;
    final boolean fr="fr".equals(Locale.getDefault().getLanguage());
    final Map<String,Button> controls=new LinkedHashMap<>();
    TextView title,link,call,frequency,radio,tx,qso,meters,session,detail,events,foot,dx,operation;
    Button updates,pair,demo,change,forget,watch;
    LinearLayout page,console,setup,rows;
    Spectrum spectrum;
    String lastRows="";

    Dashboard(MainActivity activity) {
        a=activity;
        ScrollView scroll=new ScrollView(a);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BG);
        page=column();
        scroll.addView(page);
        page.setPadding(dp(16),dp(15),dp(16),dp(32));
        scroll.setOnApplyWindowInsetsListener((view,insets)->{
            if(Build.VERSION.SDK_INT>=35)view.setPadding(0,insets.getSystemWindowInsetTop(),0,insets.getSystemWindowInsetBottom());
            return insets;
        });
        LinearLayout header=row(page);
        ImageView logo=new ImageView(a);
        logo.setImageResource(R.drawable.station);
        header.addView(logo,dp(38),dp(38));
        title=txt(header,"  FT8 AutoPilot",21,INK,true);
        weight(title);
        call=txt(header,"",15,LIME,true);
        link=txt(page,"",14,SOFT,false);
        link.setPadding(0,dp(12),0,dp(10));

        setup=box(page);
        txt(setup,t("Associer ma station","Pair my station"),21,INK,true);
        txt(setup,t("Sur le PC, ouvrez le bouton téléphone dans FT8 AutoPilot. Choisissez l’adresse du réseau privé et affichez le QR code.",
            "On your PC, open the phone button in FT8 AutoPilot. Choose your private network address and display the QR code."),15,SOFT,false);
        pair=button(setup,t("Scanner le QR code","Scan QR code"),LIME,v->a.scan());
        button(setup,t("Lire une image du QR code","Open a QR code image"),TILE,v->a.openQr());
        demo=button(setup,t("Explorer la démo hors ligne","Explore offline demo"),TILE,v->a.demo());

        console=column();
        page.addView(console);
        LinearLayout dial=box(console);
        LinearLayout top=row(dial);
        frequency=txt(top,"— MHz",26,LIME,true);
        frequency.setTypeface(Typeface.MONOSPACE,Typeface.BOLD);
        frequency.setAutoSizeTextTypeUniformWithConfiguration(15,26,1,android.util.TypedValue.COMPLEX_UNIT_SP);
        frequency.setSingleLine(true);
        weight(frequency);
        frequency.getLayoutParams().height=dp(42);
        tx=txt(top,"RX",16,MINT,true);
        radio=txt(dial,"",14,SOFT,true);
        meters=txt(dial,"",15,INK,false);
        spectrum=new Spectrum();
        dial.addView(spectrum,new LinearLayout.LayoutParams(-1,dp(69)));
        qso=txt(dial,"",18,INK,true);
        detail=txt(dial,"",14,SOFT,false);
        session=txt(dial,"",14,MINT,false);
        LinearLayout main=row(console);
        command(main,"arm",t("Armer","Arm"),LIME);
        command(main,"stop",t("Arrêt TX","Stop TX"),0xff942942);
        operation=txt(console,"",15,MINT,true);
        operation.setVisibility(View.GONE);
        LinearLayout station=row(console);
        command(station,"qsy",t("Bandes","Bands"),TILE);
        command(station,"swr",t("Contrôle ROS","SWR check"),TILE);
        LinearLayout aux=row(console);
        command(aux,"after","",TILE);
        command(aux,"band","",TILE);
        LinearLayout nav=row(console);
        command(nav,"traffic","",TILE);
        command(nav,"rotation","",TILE);
        LinearLayout lower=row(console);
        command(lower,"dx","",TILE);
        command(lower,"priority",t("Priorités","Priorities"),TILE);
        LinearLayout set=row(console);
        command(set,"filters",t("Filtres de réponse","Reply filters"),TILE);
        dx=txt(console,"",14,MINT,false);
        events=txt(console,"",13,SOFT,false);
        LinearLayout log=box(console);
        txt(log,t("DÉCODAGES   /   UTC","DECODES   /   UTC"),12,MINT,true);
        txt(log,t("Touchez un indicatif pour modifier sa priorité.","Tap a callsign to change its priority."),12,SOFT,false);
        rows=column();
        log.addView(rows);

        foot=txt(page,"",13,SOFT,false);
        watch=button(page,"",TILE,v->a.toggleWatch());
        change=button(page,t("Adresse du PC","PC address"),TILE,v->a.move());
        forget=button(page,t("Oublier la station","Forget station"),TILE,v->a.forget());
        updates=button(page,t("Vérifier les mises à jour","Check for updates"),TILE,v->a.check(true));
        txt(page,"FT8 AutoPilot   ·   Android  v"+a.version(),12,SOFT,false);
        a.setContentView(scroll);
    }
    String t(String f,String e){return fr?f:e;}
    int dp(int n){return Math.round(n*a.getResources().getDisplayMetrics().density);}
    LinearLayout column(){LinearLayout l=new LinearLayout(a);l.setOrientation(LinearLayout.VERTICAL);return l;}
    LinearLayout row(LinearLayout root){
        LinearLayout l=new LinearLayout(a);l.setGravity(Gravity.CENTER_VERTICAL);root.addView(l,new LinearLayout.LayoutParams(-1,-2));return l;
    }
    GradientDrawable bg(int color){
        GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(10));return g;
    }
    LinearLayout box(LinearLayout root){
        LinearLayout l=column();l.setBackground(bg(PANEL));l.setPadding(dp(14),dp(12),dp(14),dp(12));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,dp(6),0,dp(8));root.addView(l,p);return l;
    }
    void weight(View v){v.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));}
    TextView txt(LinearLayout root,String value,int size,int color,boolean bold){
        TextView view=new TextView(a);view.setText(value);view.setTextColor(color);view.setTextSize(size);
        if(bold)view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0,dp(3),0,dp(3));root.addView(view);return view;
    }
    Button button(LinearLayout root,String caption,int color,View.OnClickListener listener){
        Button b=new Button(a);b.setText(caption);b.setAllCaps(false);b.setTextSize(14);b.setMinWidth(0);
        b.setBackground(bg(color));b.setTextColor(color==LIME?BG:INK);b.setOnClickListener(listener);
        b.setPadding(dp(6),dp(6),dp(6),dp(6));b.setMinHeight(dp(48));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);
        if(root.getOrientation()==LinearLayout.HORIZONTAL){p.width=0;p.weight=1;}
        p.setMargins(dp(3),dp(4),dp(3),dp(4));root.addView(b,p);return b;
    }
    void command(LinearLayout root,String key,String caption,int color){
        controls.put(key,button(root,caption,color,v->a.action(key)));
    }
    void enabled(String key,boolean on){Button b=controls.get(key);b.setEnabled(on);b.setAlpha(on?1f:.60f);}
    void showWatch(){
        watch.setText(StationWatch.running?t("Arrêter la veille","Stop monitoring"):t("Alertes en arrière-plan","Background alerts"));
    }
    void connection(boolean paired,boolean demoMode,String message){
        watch.setVisibility(paired?View.VISIBLE:View.GONE);
        showWatch();
        setup.setVisibility(paired||demoMode?View.GONE:View.VISIBLE);
        console.setVisibility(paired||demoMode?View.VISIBLE:View.GONE);
        change.setVisibility(paired?View.VISIBLE:View.GONE);
        forget.setVisibility(paired||demoMode?View.VISIBLE:View.GONE);
        forget.setText(demoMode?t("Quitter la démo","Leave demo"):t("Oublier la station","Forget station"));
        link.setText(message);link.setTextColor(AMBER);
        for(String k:controls.keySet())enabled(k,false);
        console.setAlpha(demoMode?1f:.55f);
        if(!demoMode){call.setText("");tx.setText("—");radio.setText("—");}
        operation.setVisibility(View.GONE);
        foot.setText("");
    }
    String value(JSONObject j,String field,int decimals){
        return j.isNull(field)?"—":String.format(Locale.ROOT,"%."+decimals+"f",j.optDouble(field));
    }
    String label(String s){
        switch(s){
            case "manual":return t("Manuel","Manual");
            case "auto":return t("Activité","Activity");
            case "timed":return t("Horaires","Schedule");
            case "both":return t("Les deux","Both");
            case "off":return t("Réponses","Replies");
            case "cq":return "CQ";
            case "mix":return "MIX";
            case "alternate":return t("Alternance","Alternate");
            case "start":return t("Active","Active");
            case "pause":return t("Pause","Paused");
            case "stop":return t("Arrêt","Off");
            default:return s.isEmpty()?t("Actuelle","Current"):s;
        }
    }

    void render(JSONObject j, boolean demoMode) {
        boolean allowed=j.optBoolean("control")&&!demoMode, armed=j.optBoolean("armed");
        boolean ready=allowed&&j.optBoolean("ready");
        console.setAlpha(1f);console.setVisibility(View.VISIBLE);setup.setVisibility(View.GONE);
        call.setText(j.optString("call"));
        String online=j.optBoolean("online")?t("Connecté","Connected"):t("WSJT-X hors ligne","WSJT-X offline");
        link.setText(demoMode?t("DÉMO   /   Aucune commande","DEMO   /   Controls disabled"):
            online+"   •   "+(allowed?t("Pilotage","Control"):t("Lecture seule","Read-only"))+"   •   "+
            (armed?t("ARMÉ","ARMED"):t("Désarmé","Disarmed")));
        link.setTextColor(armed?AMBER:j.optBoolean("online")?MINT:RED);
        frequency.setText(j.optString("frequency","—"));
        String state=j.optString("tx");
        tx.setText(j.optBoolean("pttUnknown")?"PTT ?":state.replace(" ENABLED"," +"));
        tx.setTextColor("RX".equals(state)&&!j.optBoolean("pttUnknown")?MINT:RED);
        radio.setText(j.optString("band")+"   "+j.optString("mode")+"    "+j.optString("ap1"));
        meters.setText(value(j,"power",1)+" W     "+t("ROS ","SWR ")+value(j,"swr",1)+"     ALC "+value(j,"alc",2));
        boolean fault="fault".equals(j.optString("safety"));
        if(fault)meters.append(t("\nDéfaut ROS · vérifiez l’antenne","\nSWR fault · check antenna"));
        meters.setTextColor(fault?RED:INK);
        String station=j.optString("station");
        qso.setText(station.isEmpty()?t("En écoute","Monitoring"):station+"    "+j.optString("stage").replace('_',' '));
        detail.setText(j.optString("detail"));
        detail.setVisibility(detail.length()==0?View.GONE:View.VISIBLE);
        session.setText(j.optInt("logged")+" QSO    "+j.optString("last")+"     "+t("Suite  ","Next  ")+j.optString("next"));
        controls.get("after").setText(j.optBoolean("after")?t("Annuler l’arrêt","Cancel stop"):t("Fin après QSO","Stop after QSO"));
        controls.get("band").setText(t("Départ","Start")+"   "+label(j.optString("start")));
        controls.get("traffic").setText(t("Trafic","Traffic")+"   "+label(j.optString("traffic")));
        controls.get("rotation").setText("Rotation   "+label(j.optString("rotation")));
        controls.get("dx").setText("DX   "+label(j.optString("dx")));
        for(String k:controls.keySet())enabled(k,ready);
        JSONObject result=j.optJSONObject("operation");
        boolean busy=result!=null&&result.optBoolean("busy");
        String code=result==null?"":result.optString("code");
        String info=operationText(code);
        if(!info.isEmpty()){
            String dial=result.optString("frequency");
            if(result.has("target"))dial=result.optString("target");
            info+="   ·   "+dial+"   "+result.optString("utc")+" UTC";
            if(result.has("swr"))info+="\n"+t("ROS ","SWR ")+value(result,"swr",2)+"     "+value(result,"watts",1)+" W";
        }
        operation.setText(info);
        operation.setTextColor(busy?AMBER:java.util.Arrays.asList("measured","cleared","onBand").contains(code)?MINT:RED);
        operation.setVisibility(info.isEmpty()?View.GONE:View.VISIBLE);
        enabled("qsy",j.has("primary")&&ready&&"FT8".equals(j.optString("mode")));
        enabled("swr",j.has("limit")&&!busy);
        enabled("filters",allowed&&j.has("filters")&&!busy);
        if(j.has("plan"))enabled("rotation",!busy);
        enabled("stop",allowed);
        enabled("after",allowed&&armed);
        enabled("dx",allowed&&!busy&&j.optBoolean("online"));
        enabled("priority",allowed&&j.optBoolean("online")&&!busy);
        String spot=j.optString("spot");
        dx.setText(spot.isEmpty()?"":"DX   "+spot);
        dx.setVisibility(spot.isEmpty()?View.GONE:View.VISIBLE);
        events.setText(j.optString("cq"));
        foot.setText(demoMode?"":"PC v"+j.optString("version")+"   ·   "+a.link.address()+"\n"+
            t("Gardez cette fenêtre ouverte si vous armez depuis le téléphone.","Keep this screen open when armed from your phone."));
        JSONArray list=j.optJSONArray("decodes");
        if(list==null)list=new JSONArray();
        String id=list.toString()+allowed+busy;
        if(!id.equals(lastRows)){
            lastRows=id;
            spectrum.data=list;spectrum.invalidate();rows.removeAllViews();
            for(int i=0;i<Math.min(14,list.length());i++){
                JSONArray line=list.optJSONArray(i);
                if(line==null)continue;
                String sender=line.optString(4),msg=line.optString(3);
                TextView r=txt(rows,String.format(Locale.ROOT,"%s  %+3d  %4d  %s",line.optString(0),line.optInt(1),
                    line.optInt(2),msg),12,msg.startsWith("CQ ")?MINT:INK,false);
                r.setTypeface(Typeface.MONOSPACE);r.setMinHeight(dp(40));r.setGravity(Gravity.CENTER_VERTICAL);
                if(allowed&&!busy&&!sender.isEmpty())r.setOnClickListener(v->a.priority(sender));
            }
        }
    }

    String operationText(String code){
        switch(code){
            case "changing":return t("Changement en cours","Changing band");
            case "onBand":return t("Bande confirmée","Band confirmed");
            case "cleared":return t("ROS réinitialisé · désarmé","SWR reset · disarmed");
            case "measuring":return t("Mesure ROS · porteuse","SWR test · carrier");
            case "stopping":return t("Arrêt demandé · contrôle RX","Stopping · checking RX");
            case "measured":return t("Mesure terminée · RX vérifiée","Test complete · RX verified");
            case "high":return t("ROS élevé · bande exclue","High SWR · band excluded");
            case "checkRX":return t("RX non confirmée ! Vérifiez le PTT et la puissance.","RX unconfirmed! Check PTT and power.");
            case "restore":return t("Vérifiez la puissance sur le poste","Check rig power setting");
            case "power":return t("Puissance non vérifiée · test annulé","Power not confirmed · canceled");
            case "noReading":return t("Aucune mesure fiable","No reliable reading");
            case "unconfirmed":return t("Changement non confirmé","Band change unconfirmed");
            case "interrupted":return t("Test interrompu","Test interrupted");
            case "":return "";
            default:return t("Commande refusée · vérifiez la station","Command refused · check station");
        }
    }

    final class Spectrum extends View {
        JSONArray data=new JSONArray();
        final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        Spectrum(){super(a);setContentDescription(t("Décodages par fréquence audio","Decodes by audio frequency"));}
        protected void onDraw(Canvas c) {
            int w=getWidth(),h=getHeight()-dp(18);
            paint.setTextSize(dp(10));paint.setStrokeWidth(dp(1));
            for(int i=0;i<=6;i++){
                float x=w*i/6f;
                paint.setColor(0xff354558);c.drawLine(x,dp(4),x,h,paint);
                paint.setColor(SOFT);
                paint.setTextAlign(i==0?Paint.Align.LEFT:i==6?Paint.Align.RIGHT:Paint.Align.CENTER);
                c.drawText(i==6?"3 kHz":""+(i*500),x,h+dp(13),paint);
            }
            paint.setStrokeWidth(dp(3));
            for(int i=data.length()-1;i>=0;i--){
                JSONArray line=data.optJSONArray(i);if(line==null)continue;
                float x=w*line.optInt(2)/3000f;
                paint.setColor(line.optString(3).startsWith("CQ ")?LIME:MINT);
                paint.setAlpha(Math.max(80,255-i*6));
                c.drawLine(x,h,x,h-Math.max(dp(4),Math.min(h-dp(4),(line.optInt(1)+30)*h/44f)),paint);
            }
        }
    }
}
