/* =========================================================
   CS2 MARKET ANALYTICS - BİLDİRİM KANALLARI
   Alarm tetiklenince Discord / Telegram'a mesaj.
   - Yerelde ayarlar sunucuda (/notify/settings), sunucu alarmları
     5 dakikada bir kontrol eder.
   - Yayındaki sitede public-store.js aynı adresleri yakalar: ayarlar
     yalnızca bu tarayıcıda durur, alarmlar sayfa açıkken kontrol edilir.
   script.js, public-store.js ve i18n.js'den SONRA yüklenir.
========================================================= */

(function () {
    "use strict";

    const $ = id => document.getElementById(id);
    const T = s => (typeof window.t === "function" ? window.t(s) : s);
    const CHANNEL_NAMES = { discord: "Discord", telegram: "Telegram" };

    let view = null;

    function setMessage(text, kind) {
        const node = $("ncMessage");
        if (!node) return;
        node.textContent = text || "";
        node.className = "alert-message" + (kind ? ` ${kind}` : "");
        node.style.color = kind === "error" ? "var(--t-red)" : kind === "success" ? "var(--t-green)" : "";
    }

    function busy(on) {
        ["ncSave", "ncTest", "ncClear"].forEach(id => { const b = $(id); if (b) b.disabled = on; });
    }

    function render(data) {
        view = data || { channels: [] };
        $("ncDiscord").value = view.discord_webhook || "";
        $("ncTgToken").value = view.telegram_token || "";
        $("ncTgChat").value = view.telegram_chat_id || "";
        // Henüz kanal kurulmadıysa mesaj dili sayfanın dilinden gelsin.
        const pageLang = document.documentElement.lang === "en" ? "en" : "tr";
        const lang = (view.channels || []).length ? (view.lang || pageLang) : pageLang;
        $("ncLang").value = lang === "en" ? "en" : "tr";

        const status = $("ncStatus");
        const channels = view.channels || [];
        if (status) {
            status.textContent = channels.length
                ? channels.map(c => CHANNEL_NAMES[c] || c).join(" + ")
                : T("Kapalı");
            status.classList.toggle("nc-on", channels.length > 0);
        }
        $("ncTest").disabled = !channels.length;
        $("ncClear").hidden = !channels.length;
    }

    function updatePrivacyNote() {
        const note = $("ncPrivacyNote");
        if (!note) return;
        const browser = window.CS2Store && window.CS2Store.browserMode;
        note.textContent = browser
            ? T("Ayarların yalnızca bu tarayıcıda saklanır; sunucu mesajı gönderir ama kaydetmez. Alarmların bu sitede sayfa açıkken kontrol edilir, sayfa kapalıyken bildirim gelmez.")
            : T("Ayarların bu sunucunun veritabanında saklanır. Sunucu alarmları 5 dakikada bir kontrol eder.");
    }

    async function load() {
        try {
            render(await apiRequest("/notify/settings"));
        } catch (error) {
            render(null);
            setMessage(T("Bildirim ayarları yüklenemedi") + `: ${error.message}`, "error");
        }
    }

    function payload() {
        return {
            discord_webhook: $("ncDiscord").value.trim(),
            telegram_token: $("ncTgToken").value.trim(),
            telegram_chat_id: $("ncTgChat").value.trim(),
            lang: $("ncLang").value,
        };
    }

    async function save(event) {
        event?.preventDefault();
        busy(true);
        setMessage(T("Kaydediliyor..."));
        try {
            const data = await apiRequest("/notify/settings", { method: "PUT", body: JSON.stringify(payload()) });
            render(data);
            setMessage(data.channels?.length
                ? T("Kaydedildi. Test mesajı gönderip kontrol edebilirsin.")
                : T("Kaydedildi. Hiçbir kanal açık değil."), "success");
        } catch (error) {
            setMessage(error.message, "error");
        } finally {
            busy(false);
            render(view);
        }
    }

    async function test() {
        busy(true);
        setMessage(T("Test mesajı gönderiliyor..."));
        try {
            const data = await apiRequest("/notify/test", { method: "POST", body: "{}" });
            const results = data.results || {};
            const parts = Object.entries(results).map(([channel, r]) =>
                `${CHANNEL_NAMES[channel] || channel}: ${r.ok ? T("gönderildi") : T("gönderilemedi") + " (" + T(r.error || "?") + ")"}`);
            setMessage(parts.join(" · "), data.ok ? "success" : "error");
        } catch (error) {
            setMessage(error.message, "error");
        } finally {
            busy(false);
            render(view);
        }
    }

    async function clearChannels() {
        if (!confirm(T("Discord ve Telegram ayarları silinsin mi?"))) return;
        busy(true);
        try {
            const data = await apiRequest("/notify/settings", {
                method: "PUT",
                body: JSON.stringify({ discord_webhook: "", telegram_token: "", telegram_chat_id: "", lang: $("ncLang").value }),
            });
            render(data);
            setMessage(T("Bildirim kanalları kaldırıldı."), "success");
        } catch (error) {
            setMessage(error.message, "error");
        } finally {
            busy(false);
            render(view);
        }
    }

    function setup() {
        if (!$("notifyChannels")) return;
        $("ncForm").addEventListener("submit", save);
        $("ncTest").addEventListener("click", test);
        $("ncClear").addEventListener("click", clearChannels);
        $("ncShow").addEventListener("change", e => {
            const type = e.target.checked ? "text" : "password";
            $("ncDiscord").type = type;
            $("ncTgToken").type = type;
        });
        // Maskeli alana tıklayınca metin seçilsin: yazınca yenisiyle değişir,
        // silip kaydedince o kanal kapanır.
        ["ncDiscord", "ncTgToken"].forEach(id => $(id).addEventListener("focus", e => {
            if (e.target.value.startsWith("•")) e.target.select();
        }));
        updatePrivacyNote();
        load();
    }

    document.addEventListener("DOMContentLoaded", setup);
})();
