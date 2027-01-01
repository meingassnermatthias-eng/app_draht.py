package at.stromwaechter;

import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.util.Log;

/** Hält die App wach, solange der Zähler dauernd überwacht werden soll. Gelesen wird in Python. */
public final class Zaehlerwacht extends Service {
    private PowerManager.WakeLock wach;

    @Override
    public void onCreate() {
        super.onCreate();
        Bruecke.kanaele(this);
        wach = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "stromwaechter:zaehler");
        wach.acquire();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        var n = Bruecke.bau(this, Bruecke.WACHT, "Stromzähler wird überwacht", "Warnt vor neuen Stromspitzen.").setOngoing(true).build();
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(1, n);
        new Thread(() -> {
            try {
                Kern.adresse(this);
            } catch (RuntimeException ex) {
                Log.e("Stromwaechter", "Start fehlgeschlagen", ex);
            }
        }).start();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        if (wach.isHeld()) wach.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
