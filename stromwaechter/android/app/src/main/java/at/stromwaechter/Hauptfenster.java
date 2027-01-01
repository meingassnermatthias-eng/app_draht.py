package at.stromwaechter;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.webkit.GeolocationPermissions;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;

/** Zeigt die Oberfläche, die der interne Server der App liefert. */
public final class Hauptfenster extends Activity {
    private static final int DATEI = 1, STANDORT = 2, MELDUNGEN = 3;
    private WebView web;
    private ValueCallback<Uri[]> dateiAntwort;
    private GeolocationPermissions.Callback standortAntwort;
    private String standortSeite;

    @Override
    protected void onCreate(Bundle stand) {
        super.onCreate(stand);
        TextView warte = new TextView(this);
        warte.setText("Stromwächter startet …");
        warte.setTextSize(18);
        warte.setGravity(Gravity.CENTER);
        setContentView(warte);
        Wecker.stelle(this);
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, MELDUNGEN);
        }
        new Thread(() -> {
            try {
                String adresse = Kern.adresse(this);
                runOnUiThread(() -> zeige(adresse));
            } catch (RuntimeException ex) {
                runOnUiThread(() -> warte.setText("Start fehlgeschlagen:\n" + ex.getMessage()));
            }
        }).start();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void zeige(String adresse) {
        if (isDestroyed()) return;
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        String eigene = "http://" + Uri.parse(adresse).getAuthority() + "/";
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String ziel = r.getUrl().toString();
                if (ziel.startsWith(eigene + "handy/einstellungen")) {
                    startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
                    return true;
                }
                return !ziel.startsWith(eigene);  // Fremde Seiten nie in der App öffnen
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> antwort, FileChooserParams p) {
                if (dateiAntwort != null) dateiAntwort.onReceiveValue(null);
                dateiAntwort = antwort;
                // Viele Dateimanager kennen CSV nicht als Typ, daher alle Dateien zeigen.
                Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                try {
                    startActivityForResult(i, DATEI);
                } catch (ActivityNotFoundException ex) {
                    dateiAntwort = null;
                    return false;
                }
                return true;
            }

            @Override
            public void onGeolocationPermissionsShowPrompt(String seite, GeolocationPermissions.Callback antwort) {
                if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                    antwort.invoke(seite, true, false);
                } else {
                    standortAntwort = antwort;
                    standortSeite = seite;
                    requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION}, STANDORT);
                }
            }
        });
        setContentView(web);
        web.loadUrl(adresse);
    }

    @Override
    protected void onActivityResult(int code, int ergebnis, Intent daten) {
        super.onActivityResult(code, ergebnis, daten);
        if (code != DATEI || dateiAntwort == null) return;
        Uri u = ergebnis == RESULT_OK && daten != null ? daten.getData() : null;
        dateiAntwort.onReceiveValue(u == null ? null : new Uri[]{u});
        dateiAntwort = null;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] rechte, int[] antworten) {
        super.onRequestPermissionsResult(code, rechte, antworten);
        if (code == STANDORT && standortAntwort != null) {
            standortAntwort.invoke(standortSeite, antworten.length > 0 && antworten[0] == PackageManager.PERMISSION_GRANTED, false);
            standortAntwort = null;
        }
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
