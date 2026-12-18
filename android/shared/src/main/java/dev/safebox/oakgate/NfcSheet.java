package dev.safebox.oakgate;

import android.app.Activity;
import android.view.View;

final class NfcSheet {
    private NfcSheet() {}

    static void show(Activity activity) {
        activity.setContentView(R.layout.card_sheet);
        View sheet = activity.findViewById(R.id.sheet);
        sheet.setTranslationY(32 * activity.getResources().getDisplayMetrics().density);
        sheet.animate().translationY(0).setDuration(180).start();
    }
}
