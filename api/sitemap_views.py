import logging
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny

from blog.models import BlogPost
from courses.models import Course, Subject, Resource

logger = logging.getLogger(__name__)

CACHE_TIMEOUT = 1800  # 30 minutes


def get_sitemap_lastmod_floor(section: str):
    """
    Returns an optional minimum <lastmod> timestamp stored in Redis for a sitemap section.
    Allows signaling Google to re-index pages with today's date without altering
    Resource/Subject `updated_at` timestamps displayed in the UI.
    """
    try:
        candidates = [
            cache.get(f"sitemap:lastmod_floor:{section}"),
            cache.get("sitemap:lastmod_floor:all"),
        ]
        parsed = []
        for val in candidates:
            if not val:
                continue
            dt = parse_datetime(val) if isinstance(val, str) else val
            if dt:
                parsed.append(dt)
        return max(parsed) if parsed else None
    except Exception as e:
        logger.warning("Could not read sitemap lastmod floor for %s: %s", section, e)
        return None


def set_sitemap_lastmod_floor(sections=None, dt=None):
    """
    Sets the minimum <lastmod> timestamp in Redis for the given sitemap section(s)
    (defaults to 'resources' and 'subjects') and invalidates cached sitemap JSON.
    """
    ts = (dt or timezone.now()).isoformat()
    target_sections = sections or ["resources", "subjects"]
    for sec in target_sections:
        cache.set(f"sitemap:lastmod_floor:{sec}", ts, timeout=None)
        invalidate_sitemap_cache(sec if sec != "all" else None)
    return ts


def _apply_lastmod_floor(items, section: str, field: str = "updated_at"):
    floor = get_sitemap_lastmod_floor(section)
    if not floor:
        return items
    for item in items:
        current = item.get(field)
        if current is None or current < floor:
            item[field] = floor
    return items


def invalidate_sitemap_cache(section=None):
    """
    Clears cached sitemap data in Django cache.
    """
    try:
        if section:
            cache.delete(f"sitemap:{section}")
        else:
            cache.delete("sitemap:blogs")
            cache.delete("sitemap:resources")
            cache.delete("sitemap:subjects")
            cache.delete("sitemap:courses")
        cache.delete("sitemap:all")
    except Exception as e:
        logger.warning("Could not invalidate sitemap cache: %s", e)


class SitemapBlogsView(APIView):
    """
    Ultra-lightweight endpoint returning only slug, updated_at, and publish_date
    for all published blog posts. Direct database value projection.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        cache_key = "sitemap:blogs"
        cached_data = cache.get(cache_key)
        if cached_data is not None:
            return Response(cached_data)

        try:
            posts = list(
                BlogPost.published.all()
                .values("slug", "updated_at", "publish_date")
                .order_by("-updated_at")
            )
            _apply_lastmod_floor(posts, "blogs")
            cache.set(cache_key, posts, CACHE_TIMEOUT)
            return Response(posts)
        except Exception as e:
            logger.error("Error fetching sitemap blogs: %s", e)
            return Response([], status=500)


class SitemapResourcesView(APIView):
    """
    Ultra-lightweight endpoint returning only slug and updated_at
    for all published resources. Direct database value projection.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        cache_key = "sitemap:resources"
        cached_data = cache.get(cache_key)
        if cached_data is not None:
            return Response(cached_data)

        try:
            resources = list(
                Resource.published.all()
                .values("slug", "updated_at")
                .order_by("-updated_at")
            )
            _apply_lastmod_floor(resources, "resources")
            cache.set(cache_key, resources, CACHE_TIMEOUT)
            return Response(resources)
        except Exception as e:
            logger.error("Error fetching sitemap resources: %s", e)
            return Response([], status=500)


class SitemapSubjectsView(APIView):
    """
    Ultra-lightweight endpoint returning only slug and updated_at
    for all published subjects.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        cache_key = "sitemap:subjects"
        cached_data = cache.get(cache_key)
        if cached_data is not None:
            return Response(cached_data)

        try:
            subjects = list(
                Subject.published.all()
                .values("slug", "updated_at")
                .order_by("name")
            )
            _apply_lastmod_floor(subjects, "subjects")
            cache.set(cache_key, subjects, CACHE_TIMEOUT)
            return Response(subjects)
        except Exception as e:
            logger.error("Error fetching sitemap subjects: %s", e)
            return Response([], status=500)


class SitemapCoursesView(APIView):
    """
    Ultra-lightweight endpoint returning course hierarchy (courses, streams, years)
    for sitemap generation.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        cache_key = "sitemap:courses"
        cached_data = cache.get(cache_key)
        if cached_data is not None:
            return Response(cached_data)

        try:
            courses_qs = Course.published.prefetch_related("streams__years").all().order_by("name")
            results = []
            for course in courses_qs:
                streams_data = []
                for stream in course.streams.all():
                    years_data = [{"slug": year.slug} for year in stream.years.all() if year.slug]
                    streams_data.append({
                        "slug": stream.slug,
                        "years": years_data,
                    })
                results.append({
                    "slug": course.slug,
                    "updated_at": course.updated_at,
                    "streams": streams_data,
                })

            _apply_lastmod_floor(results, "courses")
            cache.set(cache_key, results, CACHE_TIMEOUT)
            return Response(results)
        except Exception as e:
            logger.error("Error fetching sitemap courses: %s", e)
            return Response([], status=500)


class SitemapAllView(APIView):
    """
    Consolidated endpoint returning all sitemap feeds in a single payload.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        cache_key = "sitemap:all"
        cached_data = cache.get(cache_key)
        if cached_data is not None:
            return Response(cached_data)

        try:
            blogs = list(
                BlogPost.published.all()
                .values("slug", "updated_at", "publish_date")
                .order_by("-updated_at")
            )
            resources = list(
                Resource.published.all()
                .values("slug", "updated_at")
                .order_by("-updated_at")
            )
            subjects = list(
                Subject.published.all()
                .values("slug", "updated_at")
                .order_by("name")
            )
            courses_qs = Course.published.prefetch_related("streams__years").all().order_by("name")
            courses = []
            for course in courses_qs:
                streams_data = []
                for stream in course.streams.all():
                    years_data = [{"slug": year.slug} for year in stream.years.all() if year.slug]
                    streams_data.append({
                        "slug": stream.slug,
                        "years": years_data,
                    })
                courses.append({
                    "slug": course.slug,
                    "updated_at": course.updated_at,
                    "streams": streams_data,
                })

            _apply_lastmod_floor(blogs, "blogs")
            _apply_lastmod_floor(resources, "resources")
            _apply_lastmod_floor(subjects, "subjects")
            _apply_lastmod_floor(courses, "courses")

            latest_blogs = max((b["updated_at"] for b in blogs if b.get("updated_at")), default=None)
            latest_resources = max((r["updated_at"] for r in resources if r.get("updated_at")), default=None)
            latest_subjects = max((s["updated_at"] for s in subjects if s.get("updated_at")), default=None)
            latest_courses = max((c["updated_at"] for c in courses if c.get("updated_at")), default=None)

            payload = {
                "blogs": blogs,
                "resources": resources,
                "subjects": subjects,
                "courses": courses,
                "latest_updates": {
                    "blogs": latest_blogs,
                    "resources": latest_resources,
                    "subjects": latest_subjects,
                    "courses": latest_courses,
                },
                "counts": {
                    "blogs": len(blogs),
                    "resources": len(resources),
                    "subjects": len(subjects),
                    "courses": len(courses),
                }
            }
            cache.set(cache_key, payload, CACHE_TIMEOUT)
            return Response(payload)
        except Exception as e:
            logger.error("Error generating sitemap feed: %s", e)
            return Response({"error": str(e)}, status=500)
