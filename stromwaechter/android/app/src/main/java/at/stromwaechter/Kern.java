package at.stromwaechter;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

/** Startet die Python-Logik einmal je Prozess. Nie vom Haupt-Thread aufrufen: dauert beim ersten Mal Sekunden. */
final class Kern {
    private static PyObject modul;
    private static String adresse;

    private Kern() {}

    private static synchronized PyObject modul(Context c) {
        if (modul == null) {
            Context app = c.getApplicationContext();
            if (!Python.isStarted()) Python.start(new AndroidPlatform(app));
            PyObject m = Python.getInstance().getModule("kern.handy");
            adresse = m.callAttr("starte", app.getFilesDir() + "/daten", new Bruecke(app)).toString();
            modul = m;
        }
        return modul;
    }

    static String adresse(Context c) {
        modul(c);
        return adresse;
    }

    static void hintergrund(Context c) {
        modul(c).callAttr("hintergrund");
    }

    static void spaeter(Runnable r) {
        new Handler(Looper.getMainLooper()).post(r);
    }
}
