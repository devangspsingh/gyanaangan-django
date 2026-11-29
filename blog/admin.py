from django.contrib import admin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from .models import BlogPost, Category


def _revalidate_blog_queryset(slugs):
    from api.cache_utils import bump_cache_version
    from api.sitemap_views import invalidate_sitemap_cache
    from .signals import trigger_blog_revalidation

    bump_cache_version("blog")
    invalidate_sitemap_cache("blogs")
    for slug in slugs:
        if slug:
            trigger_blog_revalidation(slug)


def make_published(modeladmin, request, queryset):
    slugs = list(queryset.values_list("slug", flat=True))
    now = timezone.now()
    queryset.filter(publish_date__isnull=True).update(status="published", publish_date=now)
    updated = queryset.update(status="published")
    _revalidate_blog_queryset(slugs)
    modeladmin.message_user(
        request,
        f"Marked {updated} blog post(s) as published and revalidated Redis + Next.js + Cloudflare caches.",
    )


def make_draft(modeladmin, request, queryset):
    slugs = list(queryset.values_list("slug", flat=True))
    updated = queryset.update(status="draft")
    _revalidate_blog_queryset(slugs)
    modeladmin.message_user(
        request,
        f"Marked {updated} blog post(s) as draft and revalidated Redis + Next.js + Cloudflare caches.",
    )


make_published.short_description = _("Mark selected posts as published")
make_draft.short_description = _("Mark selected posts as draft")


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    actions = [make_published, make_draft]
    # List view customization
    list_display = (
        "title",
        "author",
        "status",
        "publish_date",
        "is_featured",
        "view_count",
    )
    list_filter = ("status", "publish_date", "author", "is_featured")
    search_fields = ("title", "content")
    prepopulated_fields = {"slug": ("title",)}
    raw_id_fields = ("author",)
    date_hierarchy = "publish_date"
    ordering = ["status", "publish_date"]

    # Fields to show in the admin form
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "title",
                    "slug",
                    "author",
                    "category",
                    "content",
                    "excerpt",
                    "featured_image",
                )
            },
        ),
        (
            "SEO Settings",
            {
                "fields": ("meta_description", "keywords", "og_image"),
            },
        ),
        (
            "Publication Settings",
            {
                "fields": (
                    "status",
                    "publish_date",
                    "is_featured",
                    "sticky_post",
                    "view_count",
                    "reading_time",
                ),
            },
        ),
    )


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
