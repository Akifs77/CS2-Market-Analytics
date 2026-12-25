/* =========================================================
   SKINPULSE - PİYASA OLAYLARI (events.js)
   Grafiklerde dikey çizgi olarak gösterilir.
   ASIL LİSTE market_events.py içindedir (tahmin modeli oradan okur).
   Yeni olay eklerken İKİ dosyaya da aynı satırı ekle:
     { date: "YYYY-MM-DD", end: "YYYY-MM-DD" (isteğe bağlı), type: "case" | "update" | "major" | "sale" | "market", title: "..." }
   approx: true = günü tam bilinmiyor. Tarihler kamuya açık kaynaklardan derlendi.
========================================================= */

const MARKET_EVENTS = [
    { date: "2013-08-14", type: "update", title: "Arms Deal: ilk silah kasaları ve skinler" },
    { date: "2014-07-01", type: "case", title: "Operation Breakout" },
    { date: "2016-11-28", type: "case", title: "Glove Case: eldivenler oyuna geldi" },
    { date: "2018-12-06", type: "update", title: "Danger Zone ve oyunun ücretsiz olması" },
    { date: "2019-06-25", end: "2019-07-09", type: "sale", title: "Steam Yaz İndirimi 2019", approx: true },
    { date: "2019-10-28", type: "market", title: "Valve kasa anahtarı takasını kısıtladı" },
    { date: "2019-11-18", type: "case", title: "Operation Shattered Web" },
    { date: "2019-12-19", end: "2020-01-02", type: "sale", title: "Steam Kış İndirimi 2019", approx: true },
    { date: "2020-06-25", end: "2020-07-09", type: "sale", title: "Steam Yaz İndirimi 2020", approx: true },
    { date: "2020-12-03", type: "case", title: "Operation Broken Fang" },
    { date: "2020-12-22", end: "2021-01-05", type: "sale", title: "Steam Kış İndirimi 2020", approx: true },
    { date: "2021-06-24", end: "2021-07-08", type: "sale", title: "Steam Yaz İndirimi 2021", approx: true },
    { date: "2021-09-21", type: "case", title: "Operation Riptide" },
    { date: "2021-10-26", end: "2021-11-07", type: "major", title: "PGL Major Stockholm 2021" },
    { date: "2021-12-22", end: "2022-01-05", type: "sale", title: "Steam Kış İndirimi 2021", approx: true },
    { date: "2022-01-20", type: "case", title: "Dreams & Nightmares Case" },
    { date: "2022-05-09", end: "2022-05-22", type: "major", title: "PGL Major Antwerp 2022" },
    { date: "2022-06-23", end: "2022-07-07", type: "sale", title: "Steam Yaz İndirimi 2022", approx: true },
    { date: "2022-07-01", type: "case", title: "Recoil Case" },
    { date: "2022-10-31", end: "2022-11-13", type: "major", title: "IEM Rio Major 2022" },
    { date: "2022-12-22", end: "2023-01-05", type: "sale", title: "Steam Kış İndirimi 2022", approx: true },
    { date: "2023-02-09", type: "case", title: "Revolution Case" },
    { date: "2023-03-22", type: "update", title: "CS2 duyuruldu (sınırlı test)" },
    { date: "2023-05-08", end: "2023-05-21", type: "major", title: "BLAST.tv Paris Major 2023" },
    { date: "2023-06-29", end: "2023-07-13", type: "sale", title: "Steam Yaz İndirimi 2023" },
    { date: "2023-09-27", type: "update", title: "Counter-Strike 2 çıktı" },
    { date: "2023-12-21", end: "2024-01-04", type: "sale", title: "Steam Kış İndirimi 2023" },
    { date: "2024-02-06", type: "case", title: "Kilowatt Case" },
    { date: "2024-03-17", end: "2024-03-31", type: "major", title: "PGL Major Copenhagen 2024" },
    { date: "2024-06-27", end: "2024-07-11", type: "sale", title: "Steam Yaz İndirimi 2024" },
    { date: "2024-10-02", type: "update", title: "The Armory güncellemesi" },
    { date: "2024-11-30", end: "2024-12-15", type: "major", title: "Perfect World Shanghai Major 2024" },
    { date: "2024-12-19", end: "2025-01-02", type: "sale", title: "Steam Kış İndirimi 2024" },
    { date: "2025-03-31", type: "case", title: "Fever Case" },
    { date: "2025-06-03", end: "2025-06-22", type: "major", title: "BLAST.tv Austin Major 2025" },
    { date: "2025-06-26", end: "2025-07-10", type: "sale", title: "Steam Yaz İndirimi 2025" },
    { date: "2025-09-15", type: "case", title: "Sealed Genesis Terminal", approx: true },
    { date: "2025-10-22", type: "market", title: "Trade-up güncellemesi: bıçak/eldiven fiyatları çöktü" },
    { date: "2025-11-24", end: "2025-12-14", type: "major", title: "StarLadder Budapest Major 2025" },
    { date: "2025-12-18", end: "2026-01-05", type: "sale", title: "Steam Kış İndirimi 2025", approx: true },
    { date: "2026-03-15", type: "case", title: "Dead Hand Terminal", approx: true },
    { date: "2026-06-02", end: "2026-06-21", type: "major", title: "IEM Cologne Major 2026" },
    { date: "2026-06-25", end: "2026-07-09", type: "sale", title: "Steam Yaz İndirimi 2026", approx: true },
    { date: "2026-11-25", end: "2026-12-13", type: "major", title: "PGL Major Singapore 2026" },
    { date: "2026-12-17", end: "2027-01-04", type: "sale", title: "Steam Kış İndirimi 2026" },
    { date: "2027-05-31", end: "2027-06-20", type: "major", title: "FiReMAJOR Buenos Aires 2027" },
    { date: "2027-06-24", end: "2027-07-08", type: "sale", title: "Steam Yaz İndirimi 2027" },
    { date: "2027-11-22", end: "2027-12-12", type: "major", title: "Perfect World Shanghai Major 2027" }
];

// Grafikte olayın üstünde duran kısa ad.
const MARKET_EVENT_TYPES = {
    case:   { label: "Kasa",       en: "Case" },
    update: { label: "Güncelleme", en: "Update" },
    major:  { label: "Major",      en: "Major" },
    sale:   { label: "İndirim",    en: "Sale" },
    market: { label: "Piyasa",     en: "Market" }
};

// "17 Ara 2026 – 4 Oca 2027"; yıl aynıysa bir kez yazılır.
function eventDateText(event) {
    const locale = document.documentElement.lang === "en" ? "en-GB" : "tr-TR";
    const day = (key, year) => new Date(`${key}T00:00:00Z`).toLocaleDateString(locale,
        { day: "numeric", month: "short", ...(year ? { year: "numeric" } : {}), timeZone: "UTC" });
    if (!event.end) return day(event.date, true);
    return `${day(event.date, event.date.slice(0, 4) !== event.end.slice(0, 4))} – ${day(event.end, true)}`;
}
