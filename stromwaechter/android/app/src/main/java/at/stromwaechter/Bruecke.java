package at.stromwaechter;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.util.Log;

import java.net.Inet4Address;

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

    /** IPv4-Adresse im WLAN oder leer. Über das Mobilfunknetz darf nie gesucht werden. */
    public String wlan() {
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        for (Network n : cm.getAllNetworks()) {
            NetworkCapabilities k = cm.getNetworkCapabilities(n);
            LinkProperties l = cm.getLinkProperties(n);
            if (k == null || l == null || k.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                    || !(k.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || k.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))) {
                continue;
            }
            for (LinkAddress a : l.getLinkAddresses()) {
                if (a.getAddress() instanceof Inet4Address) return a.getAddress().getHostAddress();
            }
        }
        return "";
    }

    public void wacht(boolean an) {
        merker(c).edit().putBoolean(WACHT, an).apply();
        Kern.spaeter(() -> {
            if (an) starteWacht(c);
            else c.stopService(new Intent(c, Zaehlerwacht.class));
        });
    }

    /**
     * Android erlaubt den Start nur wenige Sekunden nach Neustart oder Wecker. Bis Python
     * läuft, kann es zu spät sein, darum merkt sich Java den Wunsch selbst.
     */
    static void wachtWennGewuenscht(Context c) {
        if (merker(c).getBoolean(WACHT, false)) starteWacht(c);
    }

    private static SharedPreferences merker(Context c) {
        return c.getSharedPreferences("java", Context.MODE_PRIVATE);
    }

    private static void starteWacht(Context c) {
        try {
            c.startForegroundService(new Intent(c, Zaehlerwacht.class));
        } catch (RuntimeException ex) {  // gerade verboten: der nächste Wecker versucht es wieder
            Log.w("Stromwaechter", "Zählerüberwachung nicht gestartet: " + ex.getMessage());
        }
    }
}
