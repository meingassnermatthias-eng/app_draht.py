package at.stromwaechter;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.PowerManager;
import android.util.Log;

/** Weckt die App kurz nach jeder Viertelstunde, damit Meldungen pünktlich kommen. */
public final class Wecker extends BroadcastReceiver {
    private static final long VIERTEL = 15 * 60_000L;

    static void stelle(Context c) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        PendingIntent p = PendingIntent.getBroadcast(c, 1, new Intent(c, Wecker.class),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        long wann = (System.currentTimeMillis() / VIERTEL + 1) * VIERTEL + 15_000;
        if (Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms()) {
            am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, wann, p);
        } else {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, wann, p);
        }
    }

    @Override
    public void onReceive(Context c, Intent intent) {
        stelle(c);
        Bruecke.wachtWennGewuenscht(c);
        PendingResult ergebnis = goAsync();
        PowerManager.WakeLock wach = c.getSystemService(PowerManager.class)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "stromwaechter:wecker");
        wach.acquire(50_000);
        Thread arbeit = new Thread(() -> {
            try {
                Kern.hintergrund(c);
            } catch (RuntimeException ex) {
                Log.e("Stromwaechter", "Hintergrundlauf fehlgeschlagen", ex);
            } finally {
                if (wach.isHeld()) wach.release();
            }
        });
        arbeit.start();
        new Thread(() -> {
            try {
                arbeit.join(40_000);  // Nach 60 s beendet Android die App. Bei schlechtem Netz lieber weiterlaufen lassen.
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            } finally {
                ergebnis.finish();
            }
        }).start();
    }
}
