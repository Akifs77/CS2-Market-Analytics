"""Yayın (deploy) ayarları: herkese açık mod, CORS, statik dosyalar, hız sınırı.

Yerelde hiçbir ortam değişkeni gerekmez; her şey eskisi gibi çalışır.
Sunucuda (Render vb.) şu değişkenler kullanılır:

    CS2_PUBLIC_MODE=1        Herkese açık mod. Takip listesini değiştiren
                             işlemler (skin ekle/sil/düzenle, geçmiş içe aktar)
                             sadece yöneticiye açık olur. Alarm ve envanter
                             her ziyaretçinin kendi tarayıcısında saklanır.
    CS2_ADMIN_TOKEN=...      Yönetici anahtarı (X-Admin-Token başlığı).
    CS2_CORS_ORIGINS=a,b     Ön yüz başka bir adresteyse (ör. Netlify) izinli
                             adresler, virgülle ayrılmış.
    CS2_SEED_DB=seed/seed.db.gz
                             Veritabanı yoksa ilk açılışta buradan kurulur.
    CS2_CHAT_LIMIT=20        Bir ziyaretçinin 10 dakikada sorabileceği soru.
    CS2_CHAT_GLOBAL_LIMIT=300
                             Tüm ziyaretçilerin toplamda 10 dakikada
                             sorabileceği soru (IP taklidine karşı emniyet).
    CS2_STEAM_LOOKUP_LIMIT=15
                             Bir ziyaretçinin 10 dakikada yapabileceği Steam
                             envanter sorgusu.
"""

from __future__ import annotations

import gzip
import hmac
import ipaddress
import os
import shutil
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from . import config, site, static_cache


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


PUBLIC_MODE = _flag("CS2_PUBLIC_MODE")
ADMIN_TOKEN = os.environ.get("CS2_ADMIN_TOKEN", "").strip()
CHAT_LIMIT = int(os.environ.get("CS2_CHAT_LIMIT", "20") or 20)
CHAT_GLOBAL_LIMIT = int(os.environ.get("CS2_CHAT_GLOBAL_LIMIT", "300") or 300)
STEAM_LOOKUP_LIMIT = int(os.environ.get("CS2_STEAM_LOOKUP_LIMIT", "15") or 15)
CHAT_WINDOW_SECONDS = 10 * 60

DEFAULT_ORIGINS = [
    "http://127.0.0.1:5500",
    "http://localhost:5500",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "capacitor://localhost",        # iPhone uygulaması (yerel sayfalar, uzak API)
]


def cors_origins() -> list[str]:
    extra = [
        origin.strip().rstrip("/")
        for origin in os.environ.get("CS2_CORS_ORIGINS", "").split(",")
        if origin.strip()
    ]
    return DEFAULT_ORIGINS + [o for o in extra if o not in DEFAULT_ORIGINS]


# --------------------------------------------------
# İLK KURULUM: TOHUM VERİTABANI
# --------------------------------------------------


def restore_seed_db() -> bool:
    """Veritabanı yoksa (ör. sunucu yeniden başladıysa) tohum kopyadan kurar."""

    db_path = Path(config.DB_PATH)
    if db_path.exists() and db_path.stat().st_size > 0:
        return False

    seed = Path(os.environ.get("CS2_SEED_DB", config.BASE_DIR / "seed" / "seed.db.gz"))
    if not seed.is_absolute():
        seed = config.BASE_DIR / seed
    if not seed.exists():
        return False

    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    opener = gzip.open if seed.suffix == ".gz" else open
    with opener(seed, "rb") as src, open(tmp, "wb") as dst:
        shutil.copyfileobj(src, dst)
    tmp.replace(db_path)
    print(f"Veritabanı tohum kopyadan kuruldu: {seed.name}")
    return True


def warm_caches() -> None:
    """Sunucu açılınca pahalı hesapları bir kez yapar (arka planda).

    Ücretsiz sunucu uyandıktan sonra ilk AI sorusu ve Tüm Skinler tablosu
    bu hesapları beklemesin diye. Hata olursa sessizce geçer."""
    started = time.monotonic()

    def _market_index():
        from . import market_all
        market_all._load_index()

    def _assistant():
        from . import assistant
        assistant.market_context()

    def _overview():
        # Pazar sayfası açılışındaki iki ağır istek (server/speed.py önbelleği).
        from .routes import analytics, forecast
        analytics.get_market_overview(days=30)
        forecast.get_all_signals()

    def _catalog():
        from .routes import catalog
        catalog.load_catalog()   # skin sayfası özellik kutusu beklemesin

    def _fx():
        from .routes import fx
        fx.get_usdtry()          # TL kuru ilk ziyaretçiyi bekletmesin

    def _seo():
        from . import seo
        seo.render_hub("tr")     # Google/AI tarayıcısı ilk gelişte beklemesin
        seo.render_hub("en")

    def _assistant_skins():
        # Takip edilen skinlerin AI bağlamı (tahmin + geri test) ve skin kelime dizini:
        # skin sayfasında ilk soru beklemesin.
        from . import assistant, skin_profile
        from .db import get_connection
        skin_profile._token_universe()
        skin_profile._weapon_tokens()
        with get_connection() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM items ORDER BY id LIMIT 40")]
        for item_id in ids:
            try:
                assistant.item_context(item_id)
            except Exception:
                pass

    def _assistant_questions():
        # Düzenli ifadeler, yazım hatası önbelleği, profil grupları, kasa/faz verisi,
        # olay ve hafta günü ölçümleri: ilk gerçek soru bunları beklemesin.
        from . import assistant
        for q in ("ak redline ne kadar", "kilowatt kasası", "karambit doppler",
                  "kış indirimi etkiler mi", "hafta sonu fiyatlar düşer mi", "100 dolara ne alınır"):
            try:
                assistant.chat(q, mode="rules")
            except Exception:
                pass

    # Her adım ayrı: biri hata verirse (ör. dış servis) diğerleri yine ısınır.
    for step in (_market_index, _overview, _fx, _assistant, _catalog, _seo, _assistant_skins,
                 _assistant_questions):
        try:
            step()
        except Exception as error:  # pragma: no cover - sadece günlük
            print(f"Önbellek ısıtma adımı atlandı ({step.__name__}): {error}")
    print(f"Önbellekler hazır ({time.monotonic() - started:.1f} sn).")


# --------------------------------------------------
# ERİŞİM KURALLARI
# --------------------------------------------------

# Herkese açık modda ziyaretçilerin yapabileceği yazma işlemleri.
PUBLIC_WRITE_PATHS = {
    "/assistant/chat",
    "/market/refresh",
    "/public/alerts/evaluate",
    "/public/inventory/evaluate",
    "/bot/telegram",            # imzası / gizli başlığı server/bots.py doğrular
    "/bot/discord",
    "/push/sync",           # telefon bildirimi aboneliği (server/push.py)
    "/push/unsubscribe",
    "/push/test",
    "/trade/check",         # takas hesabı (hiçbir şey kaydetmez, server/takas.py)
    "/trade/parse",
    "/tradeup/calc",        # trade-up hesabı (hiçbir şey kaydetmez, server/tradeup.py)
}

# Kullanıcı hesabı uç noktaları: herkes kendi hesabına yazar (server/accounts.py).
PUBLIC_WRITE_PREFIXES = ("/account/",)

# En büyük istek gövdesi (bayt). Hesap senkron verisi (favoriler, notlar,
# envanter...) daha büyük olabilir; diğer bütün istekler çok küçüktür.
ACCOUNT_MAX_BODY = 700 * 1024
MAX_BODY = 256 * 1024
ACCOUNT_DATA_PATH = "/account/data"


def body_limit(path: str) -> int:
    return ACCOUNT_MAX_BODY if path.rstrip("/") == ACCOUNT_DATA_PATH else MAX_BODY


class BodyLimitMiddleware:
    """Yazma isteklerinin gövdesini sınırlar (aşılırsa 413).

    Content-Length büyükse gövde hiç okunmaz. Boyutunu söylemeyen (chunked) ya
    da yanlış söyleyen isteklerde gelen parçalar okunurken sayılır; sınır
    aşılınca okuma bırakılır. Uygulamaya yalnızca tamamı sığan gövde ulaşır.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        limit = body_limit(scope["path"])
        declared = next((v for k, v in scope["headers"] if k == b"content-length"), None)
        if declared is not None and (not declared.isdigit() or len(declared) > 12 or int(declared) > limit):
            await self._reject(scope, receive, send)
            return

        chunks, size, more = [], 0, True
        while more:
            message = await receive()
            if message["type"] != "http.request":      # bağlantı yarıda koptu
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                await self._reject(scope, receive, send)
                return
            chunks.append(chunk)
            more = message.get("more_body", False)

        body, sent = b"".join(chunks), False
        chunks.clear()

        async def replay():
            nonlocal sent, body
            if sent:
                return await receive()
            sent, out, body = True, body, b""
            return {"type": "http.request", "body": out, "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(scope, receive, send):
        response = JSONResponse(
            {"detail": "İstek çok büyük. / Request too large.", "code": "too_large"},
            status_code=413, headers={"Connection": "close"})
        await response(scope, receive, send)


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 cevabı. Gönderilen değer (`input`) geri yazılmaz: cevap büyümesin,
    şifre gibi alanlar cevapta ya da günlüklerde görünmesin."""
    errors = [{k: v for k, v in e.items() if k in ("type", "loc", "msg", "ctx")}
              for e in exc.errors()[:20]]
    return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)

# Herkese açık modda kişisel veri içeren, sunucudaki ortak listeler.
# Ziyaretçiler bunları kendi tarayıcılarında tutar (public-store.js).
PRIVATE_READ_PATHS = ("/alerts", "/inventory", "/notification-history")


def is_admin(request: Request) -> bool:
    if not ADMIN_TOKEN:
        return False
    # Başlıklar latin-1 çözülür; ASCII dışı metinde compare_digest hata verir.
    sent = request.headers.get("x-admin-token", "").encode("latin-1", "replace")
    return bool(sent) and hmac.compare_digest(sent, ADMIN_TOKEN.encode("utf-8"))


def _ip_key(value: str) -> str:
    """Hız sınırı anahtarı. Tek bir IPv6 abonesi 2^64 adres kullanabildiği için
    IPv6'da /64 ağı sayılır; IP olmayan uzun metinler kısaltılır."""
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return value[:64]
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((int(ip), 64), strict=False))
    return str(ip)


def client_ip(request: Request) -> str:
    """Ziyaretçinin gerçek IP'si (IPv6'da /64 ağı), hız sınırları için.

    X-Forwarded-For'un İLK değerini ziyaretçi kendisi yazabilir (IP taklidi
    ile hız sınırı aşılırdı). Render önündeki Cloudflare'in koyduğu
    CF-Connecting-IP ziyaretçi tarafından değiştirilemez; yoksa zincirin en
    sağındaki (son vekilin gördüğü) adres kullanılır. True-Client-IP'ye
    bakılmaz: Cloudflare onu yalnızca Enterprise planda kendisi yazar, diğer
    durumda ziyaretçinin gönderdiği değer olduğu gibi gelir.
    """
    value = request.headers.get("cf-connecting-ip", "").strip()
    if value:
        return _ip_key(value)
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return _ip_key(parts[-1])
    return _ip_key(request.client.host) if request.client else "?"


def limited(per_ip: int, window: int = 10 * 60):
    """Ağır hesap yapan uçlar için: Depends(limited(60)). Yerelde sınır yok."""
    limiter = RateLimiter(per_ip=per_ip, window=window)

    def check(request: Request):
        if PUBLIC_MODE and not limiter.allow(client_ip(request)):
            raise HTTPException(429, "Çok fazla istek, biraz sonra tekrar dene. / Too many requests.")
    return check


class RateLimiter:
    """Kayan pencereli basit hız sınırı (IP başına + isteğe bağlı toplam)."""

    def __init__(self, per_ip: int, window: int = CHAT_WINDOW_SECONDS, total: int | None = None):
        self.per_ip = per_ip
        self.window = window
        self.total = total
        self.hits: dict[str, deque] = defaultdict(deque)
        self.all_hits: deque = deque()
        self._lock = threading.Lock()     # uç noktalar ayrı iş parçacıklarında çalışır

    def _trim(self, hits: deque, now: float) -> None:
        while hits and now - hits[0] > self.window:
            hits.popleft()

    def clear(self) -> None:
        self.hits.clear()
        self.all_hits.clear()

    def allow(self, ip: str, per_ip: int | None = None, total: int | None = None) -> bool:
        per_ip = self.per_ip if per_ip is None else per_ip
        total = self.total if total is None else total
        with self._lock:
            now = time.monotonic()
            self._trim(self.all_hits, now)
            hits = self.hits.get(ip)
            if hits:
                self._trim(hits, now)
                if len(hits) >= per_ip:
                    return False
            if per_ip <= 0 or (total is not None and len(self.all_hits) >= total):
                return False
            self.hits[ip].append(now)
            self.all_hits.append(now)
            if len(self.hits) > 5000:          # bellek şişmesin
                self._shrink(now)
            return True

    def _shrink(self, now: float) -> None:
        """Önce süresi dolanları siler; yetmezse en uzun süredir istek atmayanları."""
        for key in [k for k, h in self.hits.items() if not h or now - h[-1] > self.window]:
            del self.hits[key]
        if len(self.hits) > 5000:
            for key in sorted(self.hits, key=lambda k: self.hits[k][-1])[:1000]:
                del self.hits[key]


_chat_limiter = RateLimiter(CHAT_LIMIT, total=CHAT_GLOBAL_LIMIT)
_steam_limiter = RateLimiter(STEAM_LOOKUP_LIMIT)
_chat_hits = _chat_limiter.hits      # eski testlerle uyum


def chat_allowed(ip: str) -> bool:
    return _chat_limiter.allow(ip, per_ip=CHAT_LIMIT, total=CHAT_GLOBAL_LIMIT)


def steam_lookup_allowed(ip: str) -> bool:
    return _steam_limiter.allow(ip, per_ip=STEAM_LOOKUP_LIMIT)


# Her cevaba eklenen temel güvenlik başlıkları.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    # Betik kaynaklarını kısıtlamaz (sayaç kodu ve satır içi betikler çalışır);
    # <base>, eklenti, başka siteye form ve çerçeveye alma yollarını kapatır.
    "Content-Security-Policy": "base-uri 'self'; object-src 'none'; form-action 'self'; frame-ancestors 'none'",
}
# Yayında (https) tarayıcı siteyi hep https ile açsın. Tarayıcılar http'de yok sayar.
HSTS = "max-age=31536000"

# Herkese açık modda gizlenen otomatik API belgeleri.
DOC_PATHS = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}


def _blocked(detail: str, status: int = 403):
    return JSONResponse({"detail": detail, "public_mode": True}, status_code=status)


def install(app: FastAPI) -> None:
    """Erişim kurallarını, sağlık kontrolünü ve statik dosyaları ekler."""

    app.add_exception_handler(RequestValidationError, validation_error)
    # public_guard'ın içinde: önce erişim kuralı, sonra gövde okunur.
    app.add_middleware(BodyLimitMiddleware)

    @app.middleware("http")
    async def public_guard(request: Request, call_next):
        if PUBLIC_MODE and request.method != "OPTIONS":
            path = request.url.path.rstrip("/") or "/"
            admin = is_admin(request)
            write = request.method in ("POST", "PUT", "DELETE", "PATCH")

            public_write = path in PUBLIC_WRITE_PATHS or path.startswith(PUBLIC_WRITE_PREFIXES)
            if write and not public_write and not admin:
                return _blocked(
                    "Bu işlem herkese açık sitede kapalı (sadece site yöneticisi). "
                    "/ This action is disabled on the public site (admin only)."
                )

            if not write and not admin and any(
                path == p or path.startswith(p + "/") for p in PRIVATE_READ_PATHS
            ):
                return _blocked(
                    "Alarm ve envanter bilgilerin tarayıcında saklanır. "
                    "/ Alerts and inventory are stored in your browser."
                )

        if PUBLIC_MODE and request.url.path in DOC_PATHS and not is_admin(request):
            return JSONResponse({"detail": "Not Found"}, status_code=404)

        if request.url.path == "/assistant/chat" and request.method == "POST" and PUBLIC_MODE:
            if not chat_allowed(client_ip(request)):
                return _blocked(
                    "Çok fazla soru soruldu, birkaç dakika sonra tekrar dene. "
                    "/ Too many questions, please try again in a few minutes.",
                    429,
                )

        if (PUBLIC_MODE and request.method == "GET"
                and request.url.path.rstrip("/") == "/pros/inventory"
                and not is_admin(request)):
            if not steam_lookup_allowed(client_ip(request)):
                return JSONResponse(
                    {"detail": "Çok fazla envanter sorgusu, birkaç dakika sonra tekrar dene. "
                               "/ Too many inventory lookups, please try again in a few minutes.",
                     "code": "rate_limited", "public_mode": True},
                    status_code=429,
                )

        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if PUBLIC_MODE:
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    @app.get("/site-info")
    def site_info(request: Request):
        import steam_history
        from . import history_store
        from .assistant import setting

        return {
            "public_mode": PUBLIC_MODE,
            "admin": is_admin(request),
            "steam_cookie": steam_history.has_cookie(),
            "ai_key": bool(setting("ANTHROPIC_API_KEY")),
            "history": history_store.status(),   # fiyat geçmişi kalıcı mı, son kayıt
        }


# --------------------------------------------------
# ÖN YÜZ (STATİK DOSYALAR)
# --------------------------------------------------

# Sadece bu uzantılar sunulur: .py, .db, .env gibi dosyalar asla.
STATIC_TYPES = {
    ".html", ".js", ".css", ".png", ".jpg", ".jpeg", ".webp",
    ".svg", ".ico", ".webmanifest", ".woff2",
}
STATIC_NAMES = {"robots.txt"}
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico"}
STATIC_DIRS = {"", "images", "images/pwa", "fonts"}


def install_static(app: FastAPI) -> None:
    """Ön yüzü aynı sunucudan yayınlar (tek servis = CORS derdi yok).
    API yollarından SONRA çağrılmalıdır."""

    root = config.BASE_DIR

    def _resolve(name: str) -> Path | None:
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            return None
        parent = rel.parent.as_posix()
        if parent == ".":
            parent = ""
        allowed = rel.suffix.lower() in STATIC_TYPES or rel.as_posix() in STATIC_NAMES
        if parent not in STATIC_DIRS or not allowed:
            return None
        if rel.name.startswith("."):
            return None
        target = (root / rel).resolve()
        if root.resolve() not in target.parents or not target.is_file():
            return None
        return target

    def _not_found(request: Request):
        page = root / "404.html"
        if page.exists():
            return site.page_response(page, "404.html", request, status_code=404)
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    @app.get("/", include_in_schema=False)
    def frontend_index(request: Request):
        return site.page_response(root / "index.html", "index.html", request)

    @app.get("/" + static_cache.BUNDLE_NAME, include_in_schema=False)
    @app.get("/" + static_cache.JS_BUNDLE_NAME, include_in_schema=False)
    def file_bundle(request: Request):
        names = static_cache.parse_bundle_names(request.query_params.get("f"))
        suffix = request.url.path[request.url.path.rfind("."):]      # .css ya da .js
        entry = static_cache.bundle_entry(root, names) if names and names[0].endswith(suffix) else None
        if entry is None:
            return _not_found(request)
        version = request.query_params.get("v")
        current = static_cache.bundle_version(root, names)
        cache = "public, max-age=31536000, immutable" if version and version == current else "public, max-age=300"
        return static_cache.respond(request, entry, static_cache.MEDIA_TYPES[suffix], cache)

    @app.get("/{name:path}", include_in_schema=False)
    def frontend_file(name: str, request: Request):
        target = _resolve(name)
        if target is None:
            return _not_found(request)
        if target.suffix.lower() == ".html":
            # Alan adı, sayaç kodu ve skin başlığı sayfaya burada eklenir.
            return site.page_response(target, target.name, request)
        if target.name == "sw.js":
            # Servis çalışanı hep taze sorulsun (yeni sürüm hemen yayılsın).
            return FileResponse(target, media_type="text/javascript", headers={
                "Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})
        if target.suffix.lower() == ".webmanifest":
            return FileResponse(target, media_type="application/manifest+json",
                                headers={"Cache-Control": "public, max-age=3600"})
        version = request.query_params.get("v")
        if target.suffix.lower() == ".woff2":
            # Yazı tipi dosya adları içerik özeti taşır (fonts/<ad>-<özet>.woff2): hiç değişmez.
            return FileResponse(target, media_type="font/woff2",
                                headers={"Cache-Control": "public, max-age=31536000, immutable"})
        if version and version == site.asset_version(target.relative_to(root.resolve()).as_posix()):
            # Sürümlü adres (sayfa ekledi): içerik hiç değişmez, 1 yıl önbellek.
            cache = "public, max-age=31536000, immutable"
        elif target.suffix.lower() in IMAGE_TYPES:
            cache = "public, max-age=86400"
        else:
            cache = "public, max-age=300"
        if static_cache.is_compressible(target):
            # Bir kez sıkıştırılmış (br/gzip) kopya bellekten gelir.
            return static_cache.serve_file(request, target, cache)
        return FileResponse(target, headers={"Cache-Control": cache})
