package dev.safebox.oakgate;

// Incoming intents are untrusted. Only map known references to authenticated
// GET pages on the fixed wallet origin. Never forward a URL, form or token.
final class Reconnect {
    private static final String PREFIX = "oakgatereader://reconnect/";

    static String path(String link) {
        if (link == null || link.length() > 110 || !link.startsWith(PREFIX)) return "";
        String route = link.substring(PREFIX.length());
        if (route.equals("gifts")) return "/account/cards/gifts";
        if (route.equals("receive")) return "/account/receive";
        if (route.equals("scan")) return "/account/scan";
        if (route.equals("send")) return "/account/send";
        if (route.matches("asset/[a-f0-9]{64}")) return "/account/send?asset=" + route.substring(6);
        if (route.matches("payment/[A-Za-z0-9_-]{32}")) return "/account/send?payment=" + route.substring(8);
        if (route.matches("record/[a-f0-9]{32}")) return "/account/record-shares/" + route.substring(7);
        return "";
    }
}
