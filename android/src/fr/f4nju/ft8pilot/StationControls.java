package fr.f4nju.ft8pilot;

import android.app.AlertDialog;
import android.text.InputType;
import android.text.TextUtils;
import android.widget.*;
import java.util.*;
import org.json.*;

import static fr.f4nju.ft8pilot.Dashboard.*;

final class StationControls {
    final MainActivity a;
    final Dashboard ui;
    final JSONObject data;
    final String context;
    final boolean control;

    StationControls(MainActivity a,JSONObject j){
        this.a=a;ui=a.ui;data=j;context=j.optString("context");control=j.optBoolean("control");
    }
    String t(String fr,String en){return ui.t(fr,en);}
    static List<String> list(JSONArray items){
        List<String> result=new ArrayList<>();
        if(items!=null)for(int i=0;i<items.length();i++)result.add(items.optString(i));
        return result;
    }
    String fmt(String band){
        JSONObject primary=data.optJSONObject("primary");
        return band+"    "+String.format(Locale.ROOT,"%.6f MHz",primary.optLong(band)/1e6);
    }
    LinearLayout panel(){
        LinearLayout root=ui.column();
        root.setPadding(ui.dp(18),ui.dp(16),ui.dp(18),ui.dp(16));
        return root;
    }
    AlertDialog dialog(LinearLayout root){
        ScrollView scroll=new ScrollView(a);scroll.addView(root);
        AlertDialog d=new AlertDialog.Builder(a).setView(scroll).create();
        d.getWindow().setBackgroundDrawable(ui.bg(PANEL));
        return d;
    }
    void close(LinearLayout root,AlertDialog d){
        ui.button(root,t("Fermer","Close"),TILE,v->d.dismiss());
    }
    void bands(){
        LinearLayout root=panel();
        AlertDialog d=dialog(root);
        ui.txt(root,t("Changer de bande","Change band"),21,INK,true);
        ui.txt(root,t("En réception uniquement. Le poste reste désarmé. Les fréquences affichées sont les principales FT8.",
            "Receive only. The station stays disarmed. Frequencies shown are the primary FT8 dials."),14,SOFT,false);
        List<String> excluded=list(data.optJSONArray("excluded"));
        boolean ready=control&&data.optBoolean("ready")&&"FT8".equals(data.optString("mode"));
        JSONObject primary=data.optJSONObject("primary");
        for(String band:list(data.optJSONArray("bands"))){
            if(primary==null||!primary.has(band))continue;
            boolean blocked=excluded.contains(band);
            boolean same=fmt(band).endsWith(data.optString("frequency"));
            Button b=ui.button(root,fmt(band)+(blocked?t("   ·   ROS","   ·   SWR"):""),same?LIME:TILE,v->{
                d.dismiss();
                a.confirm(t("Changer de bande ?","Change band?"),fmt(band)+"\n"+t("Sans armer ni lancer d’accord.","No arming or tuning."),
                    ()->a.request("qsy",band,context));
            });
            b.setEnabled(ready&&!blocked&&!same);
            if(blocked){b.setTextColor(RED);b.setAlpha(.75f);}
        }
        close(root,d);d.show();
    }

    void swr(){
        LinearLayout root=panel();
        AlertDialog d=dialog(root);
        boolean fault="fault".equals(data.optString("safety"));
        ui.txt(root,t("Contrôle ROS","SWR check"),21,INK,true);
        ui.txt(root,data.optString("frequency")+"    "+data.optString("rig"),14,SOFT,false);
        String status=data.optBoolean("recovering")?t("Accord en cours","Tuning"):
            fault?t("Défaut ROS","SWR fault"):data.optBoolean("protection")?t("Protection activée","Protection enabled"):t("Protection désactivée","Protection disabled");
        ui.txt(root,status+"   ·   "+t("Seuil ","Limit ")+ui.value(data,"limit",1),16,fault?RED:MINT,true);
        List<String> excluded=list(data.optJSONArray("excluded"));
        ui.txt(root,t("Bandes exclues   ","Excluded bands   ")+(excluded.isEmpty()?t("aucune","none"):TextUtils.join(", ",excluded)),15,INK,false);
        ui.txt(root,t("Dernier relevé CAT   ","Last CAT reading   ")+ui.value(data,"swr",2)+"     "+ui.value(data,"power",1)+" W",15,SOFT,false);
        ui.txt(root,t("Un relevé sans puissance ne valide pas le ROS. Le test exige un FTX-1 reconnu, Hamlib, la protection ROS et une fréquence principale FT8 en réception.",
            "Readings without RF do not validate SWR. Testing requires a recognized FTX-1, Hamlib, SWR protection and a primary FT8 dial in RX."),14,SOFT,false);
        boolean test=control&&data.optBoolean("canTest"), reset=control&&data.optBoolean("canReset");
        Button measure=ui.button(root,t("Mesurer le ROS   ·   5 W","Measure SWR   ·   5 W"),test?LIME:TILE,v->{
            d.dismiss();
            a.confirm(t("Émettre une porteuse de mesure ?","Transmit a test carrier?"),
                data.optString("call")+"   "+data.optString("frequency")+"\n\n"+
                t("Consigne maximale 5 W. Arrêt demandé sous 2 s. Vérifiez l’antenne et la fréquence libre. Surveillez le poste et confirmez le retour RX. Aucun accord automatique.",
                  "Setpoint up to 5 W. Stop requested within 2 s. Check the antenna and clear frequency. Monitor the rig and verify RX. No automatic tuning."),
                ()->a.request("swrTest","5W",context));
        });
        Button clear=ui.button(root,t("Réinitialiser sans armer","Reset without arming"),TILE,v->{
            d.dismiss();
            a.confirm(t("Effacer les exclusions ROS ?","Clear SWR exclusions?"),
                t("Après vérification de l’antenne, effacer le défaut et toutes les exclusions ROS de la session. Le poste restera désarmé.",
                  "After checking the antenna, clear the fault and all session SWR exclusions. The station will stay disarmed."),
                ()->a.request("swrReset","reset",context));
        });
        measure.setEnabled(test);measure.setAlpha(test?1f:.45f);
        clear.setEnabled(reset);clear.setAlpha(reset?1f:.45f);
        close(root,d);d.show();
    }

    void plan(){
        JSONObject plan=data.optJSONObject("plan");
        if(plan==null)return;
        LinearLayout root=panel();
        AlertDialog d=dialog(root);
        boolean ready=control&&data.optBoolean("ready");
        ui.txt(root,t("Rotation des bandes","Band rotation"),21,INK,true);
        ui.txt(root,t("Les bandes suivent l’ordre de sélection. Les horaires UTC du PC sont conservés.",
            "Bands follow selection order. PC time windows are retained in UTC."),14,SOFT,false);
        String[] modes={"manual","auto","timed","both"};
        String[] selected={data.optString("rotation")};
        Button[] buttons=new Button[4];
        Runnable highlight=()->{
            for(int i=0;i<4;i++){
                boolean on=selected[0].equals(modes[i]);
                buttons[i].setBackground(ui.bg(on?LIME:TILE));
                buttons[i].setTextColor(on?BG:INK);
            }
        };
        LinearLayout row=null;
        for(int i=0;i<4;i++){
            if(i%2==0)row=ui.row(root);
            String key=modes[i];
            buttons[i]=ui.button(row,ui.label(key),TILE,v->{selected[0]=key;highlight.run();});
            buttons[i].setEnabled(ready);
        }
        highlight.run();
        List<String> auto=list(plan.optJSONArray("auto")), timed=list(plan.optJSONArray("timed"));
        JSONObject windows=plan.optJSONObject("windows");
        List<String> available=list(data.optJSONArray("bands"));
        select(root,t("Selon l’activité","By activity"),available,auto,null,ready);
        select(root,t("Rotation programmée","Scheduled rotation"),available,timed,windows,ready);
        LinearLayout interval=ui.row(root);
        ui.weight(ui.txt(interval,t("Durée par bande (min)","Time per band (min)"),14,SOFT,false));
        EditText mins=new EditText(a);
        mins.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL);
        mins.setTextColor(INK);mins.setSingleLine(true);mins.setEnabled(ready);
        mins.setText(plan.optString("minutes"));interval.addView(mins,ui.dp(88),ui.dp(52));
        if(ready)ui.button(root,t("Enregistrer la rotation","Save rotation"),LIME,v->{
            String m=mins.getText().toString().trim().replace(',','.');
            if(!m.matches("[0-9]{1,4}(\\.[0-9])?")||Double.parseDouble(m)<0.1||Double.parseDouble(m)>1440){
                mins.setError("0.1 – 1440");return;
            }
            String mode=selected[0];
            if((auto.isEmpty()&&("auto".equals(mode)||"both".equals(mode)))||
                    (timed.isEmpty()&&("timed".equals(mode)||"both".equals(mode)))){
                a.toast(t("Choisissez au moins une bande par liste active.","Select a band for each active list."));return;
            }
            d.dismiss();
            a.request("plan",mode+"|"+m+"|"+TextUtils.join(",",auto)+"|"+TextUtils.join(",",timed),context);
        });
        close(root,d);d.show();
    }
    void select(LinearLayout root,String title,List<String> available,List<String> selected,JSONObject windows,boolean ready){
        ui.txt(root,title,16,INK,true);
        TextView summary=ui.txt(root,TextUtils.join("  ›  ",selected),14,MINT,false);
        LinearLayout row=null;
        int i=0;
        for(String band:available){
            if(i++%4==0)row=ui.row(root);
            boolean locked=windows!=null&&windows.has(band);
            Button b=ui.button(row,band,TILE,v->{
                if(locked){a.toast(band+"   "+windows.optString(band)+" UTC");return;}
                if(!selected.remove(band))selected.add(band);
                summary.setText(TextUtils.join("  ›  ",selected));
                v.setBackground(ui.bg(selected.contains(band)?MINT:TILE));
                ((Button)v).setTextColor(selected.contains(band)?BG:INK);
            });
            b.setEnabled(ready);
            if(selected.contains(band)){b.setBackground(ui.bg(locked?AMBER:MINT));b.setTextColor(BG);}
        }
        if(windows!=null)for(String band:available)if(windows.has(band))
            ui.txt(root,band+"   "+windows.optString(band)+" UTC",13,AMBER,false);
    }

    void filters(){
        String mask=data.optString("filters");
        if(mask.length()!=5)return;
        String[] items={t("Exclure les stations déjà contactées","Exclude previously worked stations"),
            t("Stations rares uniquement","Rare stations only"),t("Favoriser les trajets favorables","Prefer favorable paths"),
            t("Priorité aux indicatifs spéciaux","Prioritize special calls"),t("DXCC non confirmés uniquement","Unconfirmed DXCC only")};
        boolean[] checked=new boolean[5];
        for(int i=0;i<5;i++)checked[i]=mask.charAt(i)=='1';
        new AlertDialog.Builder(a).setTitle(t("Filtres de réponse","Reply filters")).setMultiChoiceItems(items,checked,(d,i,on)->checked[i]=on)
            .setNegativeButton(android.R.string.cancel,null).setPositiveButton(t("Appliquer","Apply"),(d,n)->{
                StringBuilder value=new StringBuilder();
                for(boolean on:checked)value.append(on?"1":"0");
                a.request("filters",value.toString(),context);
            }).show();
    }
}
