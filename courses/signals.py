import logging
import threading
import requests
from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import Resource, Subject, Course, Notification, Stream, SpecialPage
from core.models import Banner
from api.cache_utils import bump_cache_version
from api.sitemap_views import invalidate_sitemap_cache

logger = logging.getLogger(__name__)


def _send_frontend_revalidation(paths):
    """
    Sends a webhook request to Next.js /api/revalidate for multiple paths.
    """
    webhook_url = getattr(settings, "FRONTEND_REVALIDATE_URL", None)
    secret_token = getattr(settings, "REVALIDATE_SECRET_TOKEN", None)

    if not webhook_url or not secret_token or not paths:
        logger.warning(
            "Frontend revalidation skipped: FRONTEND_REVALIDATE_URL or REVALIDATE_SECRET_TOKEN not configured."
        )
        return

    payload = {
        "secret": secret_token,
        "paths": list(paths),
    }

    try:
        response = requests.post(webhook_url, json=payload, timeout=5)
        if response.status_code == 200:
            logger.info("Successfully revalidated Next.js cache for paths: %s", paths)
        else:
            logger.warning(
                "Next.js revalidation failed for paths %s with status %s: %s",
                paths,
                response.status_code,
                response.text,
            )
    except requests.RequestException as e:
        logger.error("Failed to connect to Next.js revalidation endpoint: %s", str(e))


def _purge_cloudflare_cache(urls):
    """
    Purges Cloudflare Edge Cache for specified URLs.
    """
    zone_id = getattr(settings, "CLOUDFLARE_ZONE_ID", None)
    api_token = getattr(settings, "CLOUDFLARE_API_TOKEN", None)

    if not zone_id or not api_token or not urls:
        logger.info(
            "Cloudflare edge purge skipped: CLOUDFLARE_ZONE_ID or CLOUDFLARE_API_TOKEN not configured."
        )
        return

    purge_url = f"https://api.cloudflare.com/client/v4/zones/{zone_id}/purge_cache"
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    url_list = list(urls)
    # Cloudflare allows up to 30 URLs per purge_cache request
    for i in range(0, len(url_list), 30):
        batch = url_list[i:i + 30]
        payload = {"files": batch}
        try:
            response = requests.post(purge_url, json=payload, headers=headers, timeout=5)
            res_data = response.json() if response.content else {}
            if response.status_code == 200 and res_data.get("success"):
                logger.info("Successfully purged Cloudflare edge cache for %d URLs", len(batch))
            else:
                logger.warning(
                    "Cloudflare edge purge returned status %s: %s",
                    response.status_code,
                    res_data.get("errors") or response.text,
                )
        except requests.RequestException as e:
            logger.error("Failed to connect to Cloudflare Purge API: %s", str(e))


def _run_all_revalidations(paths, urls):
    """
    Executes both Next.js revalidation and Cloudflare edge cache purge in the background.
    """
    _send_frontend_revalidation(paths)
    _purge_cloudflare_cache(urls)


def trigger_paths_revalidation(paths):
    """
    Triggers revalidation in a background daemon thread after DB transaction commit.
    """
    if not paths:
        return

    clean_paths = sorted(list(set(p for p in paths if p)))
    clean_urls = [f"https://gyanaangan.in{p}" for p in clean_paths]

    def _on_commit():
        thread = threading.Thread(
            target=_run_all_revalidations,
            args=(clean_paths, clean_urls),
            daemon=True,
            name=f"RevalidateCourses-{len(clean_paths)}",
        )
        thread.start()

    transaction.on_commit(_on_commit)


@receiver(post_save, sender=Resource)
def update_subject_last_resource_updated(sender, instance, **kwargs):
    if instance.subject:
        try:
            # Update subject's last_resource_updated timestamp directly in DB
            Subject.objects.filter(pk=instance.subject.pk).update(
                last_resource_updated_at=instance.updated_at
            )
        except Exception as e:
            logger.warning("Could not update subject last_resource_updated_at: %s", e)


def _get_special_page_paths_for_subject(subject, resource_slug=None):
    """
    Finds and returns paths for all SpecialPage entries associated with the given subject.
    """
    paths = []
    if not subject:
        return paths
    try:
        special_pages = SpecialPage.objects.filter(
            course__streams__subjects=subject,
            stream__subjects=subject,
            year__subjects=subject,
        ).select_related("course", "stream", "year").distinct()
        for sp in special_pages:
            if sp.course and sp.stream and sp.year:
                c, s, y = sp.course.slug, sp.stream.slug, sp.year.slug
                paths.append(f"/{c}/{s}/{y}")
                paths.append(f"/{c}/{s}/{y}/{subject.slug}")
                if resource_slug:
                    paths.append(f"/{c}/{s}/{y}/{subject.slug}/{resource_slug}")
    except Exception as e:
        logger.warning("Could not resolve special pages for subject %s: %s", getattr(subject, "slug", ""), e)
    return paths


@receiver(post_save, sender=Resource)
@receiver(post_delete, sender=Resource)
def on_resource_changed(sender, instance, **kwargs):
    bump_cache_version("resources")
    invalidate_sitemap_cache("resources")
    paths = [
        "/",
        "/resources",
        "/sitemap-resources.xml",
        "/sitemap.xml",
        "/sitemap-all.xml",
    ]
    if instance.slug:
        paths.append(f"/resources/{instance.slug}")
    if instance.subject and instance.subject.slug:
        paths.append(f"/subjects/{instance.subject.slug}")
        paths.extend(_get_special_page_paths_for_subject(instance.subject, instance.slug))
        try:
            for course_slug in Course.objects.filter(streams__subjects=instance.subject).values_list("slug", flat=True).distinct():
                if course_slug:
                    paths.append(f"/{course_slug}")
        except Exception as e:
            logger.warning("Could not resolve course slugs for resource revalidation: %s", e)
    trigger_paths_revalidation(paths)


@receiver(post_save, sender=Subject)
@receiver(post_delete, sender=Subject)
def on_subject_changed(sender, instance, **kwargs):
    bump_cache_version("subjects")
    invalidate_sitemap_cache("subjects")
    paths = [
        "/",
        "/subjects",
        "/sitemap-subjects.xml",
        "/sitemap.xml",
        "/sitemap-all.xml",
    ]
    if instance.slug:
        paths.append(f"/subjects/{instance.slug}")
        paths.extend(_get_special_page_paths_for_subject(instance))
    try:
        for course_slug in Course.objects.filter(streams__subjects=instance).values_list("slug", flat=True).distinct():
            if course_slug:
                paths.append(f"/{course_slug}")
    except Exception as e:
        logger.warning("Could not resolve course slugs for subject revalidation: %s", e)
    trigger_paths_revalidation(paths)


@receiver(post_save, sender=Course)
@receiver(post_delete, sender=Course)
def on_course_changed(sender, instance, **kwargs):
    bump_cache_version("courses")
    invalidate_sitemap_cache("courses")
    paths = [
        "/",
        "/courses",
        "/sitemap-courses.xml",
        "/sitemap.xml",
        "/sitemap-all.xml",
    ]
    if instance.slug:
        paths.append(f"/{instance.slug}")
    trigger_paths_revalidation(paths)


@receiver(post_save, sender=Stream)
@receiver(post_delete, sender=Stream)
def on_stream_changed(sender, instance, **kwargs):
    bump_cache_version("streams")
    bump_cache_version("courses")
    invalidate_sitemap_cache("courses")
    paths = [
        "/",
        "/courses",
        "/sitemap-courses.xml",
        "/sitemap.xml",
        "/sitemap-all.xml",
    ]
    trigger_paths_revalidation(paths)


@receiver(post_save, sender=SpecialPage)
@receiver(post_delete, sender=SpecialPage)
def on_special_page_changed(sender, instance, **kwargs):
    bump_cache_version("special_pages")
    paths = ["/"]
    if instance.course and instance.stream and instance.year:
        c = instance.course.slug
        s = instance.stream.slug
        y = instance.year.slug
        paths.append(f"/{c}/{s}/{y}")
        paths.append(f"/{c}/{s}")
        paths.append(f"/{c}")
    trigger_paths_revalidation(paths)


@receiver(post_save, sender=Notification)
@receiver(post_delete, sender=Notification)
def on_notification_changed(sender, instance, **kwargs):
    bump_cache_version("notifications")
    trigger_paths_revalidation(["/"])


@receiver(post_save, sender=Banner)
@receiver(post_delete, sender=Banner)
def on_banner_changed(sender, instance, **kwargs):
    bump_cache_version("banners")
    trigger_paths_revalidation(["/"])

