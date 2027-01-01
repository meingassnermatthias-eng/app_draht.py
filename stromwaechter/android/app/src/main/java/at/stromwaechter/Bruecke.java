package at.stromwaechter;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

/** Wird von Python aufgerufen: Meldungen anzeigen, Zählerüberwachung ein- und ausschalten. */
public final class Bruecke {
    static final String HINWEIS = "hinweis", SPITZE = "spitze", WACHT = "wacht";
    private final Context c;

    Bruecke(Context app) {
        c = app;
        kanaele(app);
    }

    static void kanaele(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(HINWEIS, "Günstige Zeiten", NotificationManager.IMPORTANCE_DEFAULT));
        nm.createNotificationChannel(new NotificationChannel(SPITZE, "Warnung vor Stromspitzen", NotificationManager.IMPORTANCE_HIGH));
        nm.createNotificationChannel(new NotificationChannel(WACHT, "Zählerüberwachung läuft", NotificationManager.IMPORTANCE_MIN));
    }

    static Notification.Builder bau(Context c, String kanal, String titel, String text) {
        PendingIntent oeffnen = PendingIntent.getActivity(c, 0,
                new Intent(c, Hauptfenster.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(c, kanal).setSmallIcon(R.drawable.meldung).setColor(c.getColor(R.color.blau))
                .setContentTitle(titel).setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text))
                .setContentIntent(oeffnen);
    }

    public void melde(String titel, String text, int wichtig) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (!nm.areNotificationsEnabled()) {
            throw new IllegalStateException("Benachrichtigungen sind in den Android-Einstellungen abgeschaltet");
        }
        nm.notify(titel.hashCode(), bau(c, wichtig >= 4 ? SPITZE : HINWEIS, titel, text).setAutoCancel(true).build());
    }

    public void wacht(boolean an) {
        Kern.spaeter(() -> {
            Intent i = new Intent(c, Zaehlerwacht.class);
            try {
                if (an) c.startForegroundService(i);
                else c.stopService(i);
            } catch (RuntimeException ex) {  // Start aus dem Hintergrund verboten: beim nächsten Öffnen
                Log.w("Stromwaechter", "Zählerüberwachung nicht gestartet", ex);
            }
        });
    }
}
