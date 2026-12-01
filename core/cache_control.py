import logging
from urllib.parse import urlparse
import requests
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.shortcuts import redirect, render

from api.cache_utils import bump_cache_version
from api.sitemap_views import invalidate_sitemap_cache, set_sitemap_lastmod_floor
from courses.signals import _send_frontend_revalidation, _purge_cloudflare_cache

logger = logging.getLogger(__name__)

CACHE_PREFIXES = [
    "resources",
    "subjects",
    "courses",
    "streams",
    "special_pages",
    "notifications",
    "banners",
    "blog",
    "categories",
]

KEY_SITE_PATHS = [
    "/",
    "/courses",
    "/subjects",
    "/resources",
    "/blog",
    "/sitemap.xml",
    "/sitemap-all.xml",
    "/sitemap-courses.xml",
    "/sitemap-subjects.xml",
    "/sitemap-resources.xml",
    "/sitemap-blogs.xml",
]


def clear_redis_cache(prefix: str = "all") -> str:
    if prefix == "all":
        cache.clear()
        for p in CACHE_PREFIXES:
            bump_cache_version(p)
        for s in ("resources", "subjects", "courses", "blogs"):
            invalidate_sitemap_cache(s)
        return "Cleared entire Redis cache and bumped all entity cache versions."

    bump_cache_version(prefix)
    if prefix in ("resources", "subjects", "courses"):
        invalidate_sitemap_cache(prefix)
    elif prefix in ("blog", "categories"):
        invalidate_sitemap_cache("blogs")
    return f"Bumped Redis cache version for '{prefix}'."


def purge_cloudflare_everything() -> tuple[bool, str]:
    zone_id = getattr(settings, "CLOUDFLARE_ZONE_ID", None)
    api_token = getattr(settings, "CLOUDFLARE_API_TOKEN", None)
    if not zone_id or not api_token:
        return False, "Cloudflare not configured (CLOUDFLARE_ZONE_ID / CLOUDFLARE_API_TOKEN missing)."

    purge_url = f"https://api.cloudflare.com/client/v4/zones/{zone_id}/purge_cache"
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    try:
        resp = requests.post(purge_url, json={"purge_everything": True}, headers=headers, timeout=10)
        data = resp.json() if resp.content else {}
        if resp.status_code == 200 and data.get("success"):
            return True, "Successfully purged ALL Cloudflare edge cache."
        return False, f"Cloudflare purge failed ({resp.status_code}): {data.get('errors') or resp.text}"
    except requests.RequestException as exc:
        return False, f"Cloudflare request error: {exc}"


def normalize_paths_input(raw_text: str) -> list[str]:
    paths = []
    for line in (raw_text or "").replace(",", "\n").splitlines():
        item = line.strip()
        if not item:
            continue
        if item.startswith("http://") or item.startswith("https://"):
            parsed = urlparse(item)
            item = parsed.path or "/"
        if not item.startswith("/"):
            item = "/" + item
        if item not in paths:
            paths.append(item)
    return paths


def revalidate_nextjs_paths_sync(paths: list[str]) -> tuple[bool, str]:
    webhook_url = getattr(settings, "FRONTEND_REVALIDATE_URL", None)
    secret_token = getattr(settings, "REVALIDATE_SECRET_TOKEN", None)
    if not webhook_url or not secret_token:
        return False, "Next.js revalidation not configured (FRONTEND_REVALIDATE_URL / REVALIDATE_SECRET_TOKEN missing)."
    if not paths:
        return False, "No paths provided."
    try:
        resp = requests.post(
            webhook_url,
            json={"secret": secret_token, "paths": paths},
            timeout=15,
        )
        if resp.status_code == 200:
            return True, f"Next.js ISR revalidated {len(paths)} path(s): {', '.join(paths[:6])}{'...' if len(paths) > 6 else ''}"
        return False, f"Next.js revalidation failed ({resp.status_code}): {resp.text[:300]}"
    except requests.RequestException as exc:
        return False, f"Next.js revalidation request error: {exc}"


def revalidate_all_nextjs_sync() -> tuple[bool, str]:
    """
    Revalidates the ENTIRE Next.js App Router ISR cache by calling
    revalidatePath('/', 'layout') via /api/revalidate.
    """
    webhook_url = getattr(settings, "FRONTEND_REVALIDATE_URL", None)
    secret_token = getattr(settings, "REVALIDATE_SECRET_TOKEN", None)
    if not webhook_url or not secret_token:
        return False, "Next.js revalidation not configured (FRONTEND_REVALIDATE_URL / REVALIDATE_SECRET_TOKEN missing)."
    try:
        resp = requests.post(
            webhook_url,
            json={"secret": secret_token, "path": "/", "type": "layout"},
            timeout=15,
        )
        if resp.status_code == 200:
            return True, "Revalidated ENTIRE Next.js ISR cache (path='/', type='layout')."
        return False, f"Next.js full revalidation failed ({resp.status_code}): {resp.text[:300]}"
    except requests.RequestException as exc:
        return False, f"Next.js full revalidation request error: {exc}"


@staff_member_required
def cache_control_view(request):
    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "clear_redis_all":
            msg = clear_redis_cache("all")
            messages.success(request, msg)

        elif action == "clear_redis_prefix":
            prefix = request.POST.get("prefix", "").strip()
            if prefix in CACHE_PREFIXES:
                msg = clear_redis_cache(prefix)
                messages.success(request, msg)
            else:
                messages.error(request, f"Unknown cache prefix: {prefix}")

        elif action == "revalidate_paths":
            raw_paths = request.POST.get("paths", "")
            paths = normalize_paths_input(raw_paths)
            if not paths:
                messages.warning(request, "Please enter at least one path or URL to revalidate.")
            else:
                ok, msg = revalidate_nextjs_paths_sync(paths)
                if ok:
                    messages.success(request, msg)
                else:
                    messages.error(request, msg)
                # Also purge matching URLs from Cloudflare
                urls = [f"https://gyanaangan.in{p}" for p in paths]
                _purge_cloudflare_cache(urls)

        elif action == "revalidate_nextjs_all":
            ok, msg = revalidate_all_nextjs_sync()
            if ok:
                messages.success(request, msg)
            else:
                messages.error(request, msg)

        elif action == "revalidate_key_pages":
            ok, msg = revalidate_nextjs_paths_sync(KEY_SITE_PATHS)
            if ok:
                messages.success(request, msg)
            else:
                messages.error(request, msg)

        elif action == "bump_sitemap_lastmod":
            scope = request.POST.get("scope", "resources_subjects")
            sections = ["all"] if scope == "all" else ["resources", "subjects"]
            ts = set_sitemap_lastmod_floor(sections=sections)
            sitemap_paths = [
                "/sitemap.xml",
                "/sitemap-all.xml",
                "/sitemap-resources.xml",
                "/sitemap-subjects.xml",
                "/sitemap-courses.xml",
                "/sitemap-blogs.xml",
            ]
            ok, msg = revalidate_nextjs_paths_sync(sitemap_paths)
            _purge_cloudflare_cache([f"https://gyanaangan.in{p}" for p in sitemap_paths])
            messages.success(
                request,
                f"Bumped sitemap <lastmod> for {', '.join(sections)} to {ts} (UI timestamps unchanged). {msg}",
            )

        elif action == "purge_cloudflare_all":
            ok, msg = purge_cloudflare_everything()
            if ok:
                messages.success(request, msg)
            else:
                messages.error(request, msg)

        elif action == "purge_everything":
            messages.success(request, clear_redis_cache("all"))
            ok_next, msg_next = revalidate_all_nextjs_sync()
            (messages.success if ok_next else messages.warning)(request, msg_next)
            ok_cf, msg_cf = purge_cloudflare_everything()
            (messages.success if ok_cf else messages.warning)(request, msg_cf)

        return redirect("admin_cache_control")

    context = {
        **admin.site.each_context(request),
        "title": "Cache Control (Redis, Next.js ISR & Cloudflare)",
        "cache_prefixes": CACHE_PREFIXES,
        "has_nextjs_revalidate": bool(
            getattr(settings, "FRONTEND_REVALIDATE_URL", "")
            and getattr(settings, "REVALIDATE_SECRET_TOKEN", "")
        ),
        "has_cloudflare": bool(
            getattr(settings, "CLOUDFLARE_ZONE_ID", "")
            and getattr(settings, "CLOUDFLARE_API_TOKEN", "")
        ),
        "nextjs_url": getattr(settings, "FRONTEND_REVALIDATE_URL", ""),
    }
    return render(request, "admin/cache_control.html", context)
