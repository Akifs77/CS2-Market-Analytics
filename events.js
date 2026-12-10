/* =========================================================
   CS2 MARKET ANALYTICS - PİYASA OLAYLARI (events.js)
   Grafiklerde dikey çizgi olarak gösterilir.
   Yeni olay eklemek için listeye bir satır ekle:
     { date: "YYYY-MM-DD", end: "YYYY-MM-DD" (isteğe bağlı), type: "case" | "update" | "major" | "market", title: "..." }
   Tarihler kamuya açık kaynaklardan derlendi; birkaç günlük kayma olabilir.
========================================================= */

const MARKET_EVENTS = [
    { date: "2013-08-14", type: "update", title: "Arms Deal: ilk silah kasaları ve skinler" },
    { date: "2014-07-01", type: "case",   title: "Operation Breakout" },
    { date: "2016-11-28", type: "case",   title: "Glove Case: eldivenler oyuna geldi" },
    { date: "2018-12-06", type: "update", title: "Danger Zone ve oyunun ücretsiz olması" },
    { date: "2019-10-28", type: "market", title: "Valve kasa anahtarı takasını kısıtladı" },
    { date: "2019-11-18", type: "case",   title: "Operation Shattered Web" },
    { date: "2020-12-03", type: "case",   title: "Operation Broken Fang" },
    { date: "2021-09-21", type: "case",   title: "Operation Riptide" },
    { date: "2021-10-26", end: "2021-11-07", type: "major", title: "PGL Major Stockholm 2021" },
    { date: "2022-01-20", type: "case",   title: "Dreams & Nightmares Case" },
    { date: "2022-05-09", end: "2022-05-22", type: "major", title: "PGL Major Antwerp 2022" },
    { date: "2022-07-01", type: "case",   title: "Recoil Case" },
    { date: "2022-10-31", end: "2022-11-13", type: "major", title: "IEM Rio Major 2022" },
    { date: "2023-02-09", type: "case",   title: "Revolution Case" },
    { date: "2023-03-22", type: "update", title: "CS2 duyuruldu (sınırlı test)" },
    { date: "2023-05-08", end: "2023-05-21", type: "major", title: "BLAST.tv Paris Major 2023" },
    { date: "2023-09-27", type: "update", title: "Counter-Strike 2 çıktı" },
    { date: "2024-02-06", type: "case",   title: "Kilowatt Case" },
    { date: "2024-03-17", end: "2024-03-31", type: "major", title: "PGL Major Copenhagen 2024" },
    { date: "2024-10-02", type: "update", title: "The Armory güncellemesi" },
    { date: "2024-11-30", end: "2024-12-15", type: "major", title: "Perfect World Shanghai Major 2024" },
    { date: "2025-03-31", type: "case",   title: "Fever Case" },
    { date: "2025-06-03", end: "2025-06-22", type: "major", title: "BLAST.tv Austin Major 2025" },
    { date: "2025-10-22", type: "market", title: "Trade-up güncellemesi: bıçak/eldiven fiyatları çöktü" },
    { date: "2025-11-24", end: "2025-12-14", type: "major", title: "StarLadder Budapest Major 2025" },
    { date: "2026-06-02", end: "2026-06-21", type: "major", title: "IEM Cologne Major 2026" },
    { date: "2026-11-25", end: "2026-12-13", type: "major", title: "PGL Major Singapore 2026" }
];

const MARKET_EVENT_TYPES = {
    case:   { label: "Kasa / Operasyon", short: "K", color: "#4aa3ff" },
    update: { label: "Güncelleme",       short: "G", color: "#b07cff" },
    major:  { label: "Major",            short: "M", color: "#19c37d" },
    market: { label: "Piyasa olayı",     short: "!", color: "#f0474f" }
};
