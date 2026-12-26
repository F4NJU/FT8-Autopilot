package fr.f4nju.ft8pilot;

import android.content.*;
import android.content.pm.PackageInstaller;
import android.widget.Toast;
import java.util.Locale;

public final class InstallResult extends BroadcastReceiver {
    @Override public void onReceive(Context c,Intent intent) {
        int status=intent.getIntExtra(PackageInstaller.EXTRA_STATUS,PackageInstaller.STATUS_FAILURE);
        if(status==PackageInstaller.STATUS_PENDING_USER_ACTION){
            Intent confirmation=intent.getParcelableExtra(Intent.EXTRA_INTENT);
            if(confirmation!=null)c.startActivity(confirmation.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }else if(status!=PackageInstaller.STATUS_SUCCESS){
            Toast.makeText(c,"fr".equals(Locale.getDefault().getLanguage())?
                "Mise à jour non installée":"Update not installed",Toast.LENGTH_LONG).show();
        }
    }
}
