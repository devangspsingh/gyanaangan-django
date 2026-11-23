import logging
from django.contrib.auth import get_user_model
from django.db.models.signals import pre_save, post_save, post_delete
from django.dispatch import receiver

from accounts.models import Profile, StudentProfile
from api.cache_utils import bump_cache_version
from courses.models import Resource, SpecialPage
from courses.signals import trigger_paths_revalidation

logger = logging.getLogger(__name__)
User = get_user_model()


def _invalidate_contributor_caches(user_id):
    """
    Invalidates Redis 'resources' cache and triggers Next.js / Cloudflare
    revalidation ONLY if the user has contributed published resources.
    """
    if not user_id:
        return

    contributed_resources = list(
        Resource.published.filter(uploaded_by_id=user_id)
        .select_related("subject")
        .only("id", "slug", "subject__id", "subject__slug")
    )
    if not contributed_resources:
        return

    # 1. Immediately invalidate Redis cache for unauthenticated resource endpoints
    bump_cache_version("resources")

    # 2. Collect exact frontend paths displaying this contributor's details
    paths = {"/resources"}
    subject_special_pages = {}

    for resource in contributed_resources:
        if resource.slug:
            paths.add(f"/resources/{resource.slug}")

        subject = resource.subject
        if not subject or not subject.slug:
            continue

        paths.add(f"/subjects/{subject.slug}")

        if subject.pk not in subject_special_pages:
            try:
                subject_special_pages[subject.pk] = list(
                    SpecialPage.objects.filter(
                        course__streams__subjects=subject,
                        stream__subjects=subject,
                        year__subjects=subject,
                    )
                    .select_related("course", "stream", "year")
                    .distinct()
                )
            except Exception as e:
                logger.warning(
                    "Could not resolve special pages for subject %s: %s",
                    subject.slug,
                    e,
                )
                subject_special_pages[subject.pk] = []

        for sp in subject_special_pages[subject.pk]:
            if sp.course and sp.stream and sp.year:
                c, s, y = sp.course.slug, sp.stream.slug, sp.year.slug
                paths.add(f"/{c}/{s}/{y}/{subject.slug}")
                if resource.slug:
                    paths.add(f"/{c}/{s}/{y}/{subject.slug}/{resource.slug}")

    trigger_paths_revalidation(paths)


# ---------------------------------------------------------------------------
# StudentProfile signals (branch / year shown in ResourceUploaderSerializer)
# ---------------------------------------------------------------------------

@receiver(pre_save, sender=StudentProfile)
def track_student_profile_contributor_changes(sender, instance, **kwargs):
    if not instance.pk:
        instance._contributor_fields_changed = bool(
            instance.course_id and instance.stream_id and instance.year_id
        )
        return

    old = (
        StudentProfile.objects.filter(pk=instance.pk)
        .values("stream_id", "year_id", "is_profile_complete")
        .first()
    )
    if not old:
        instance._contributor_fields_changed = True
        return

    new_is_complete = bool(
        instance.course_id and instance.stream_id and instance.year_id
    )
    instance._contributor_fields_changed = (
        old["stream_id"] != instance.stream_id
        or old["year_id"] != instance.year_id
        or old["is_profile_complete"] != new_is_complete
    )


@receiver(post_save, sender=StudentProfile)
def on_student_profile_saved(sender, instance, **kwargs):
    if getattr(instance, "_contributor_fields_changed", False):
        _invalidate_contributor_caches(instance.user_id)


@receiver(post_delete, sender=StudentProfile)
def on_student_profile_deleted(sender, instance, **kwargs):
    _invalidate_contributor_caches(instance.user_id)


# ---------------------------------------------------------------------------
# Profile signals (profile_pic / img_google_url shown in ResourceUploaderSerializer)
# ---------------------------------------------------------------------------

@receiver(pre_save, sender=Profile)
def track_profile_contributor_changes(sender, instance, **kwargs):
    if not instance.pk:
        instance._contributor_fields_changed = True
        return

    old = (
        Profile.objects.filter(pk=instance.pk)
        .values("profile_pic", "img_google_url")
        .first()
    )
    if not old:
        instance._contributor_fields_changed = True
        return

    new_pic_name = getattr(instance.profile_pic, "name", "") or ""
    old_pic_name = old["profile_pic"] or ""
    instance._contributor_fields_changed = (
        old_pic_name != new_pic_name
        or (old["img_google_url"] or "") != (instance.img_google_url or "")
    )


@receiver(post_save, sender=Profile)
def on_profile_saved(sender, instance, **kwargs):
    if getattr(instance, "_contributor_fields_changed", False):
        _invalidate_contributor_caches(instance.user_id)


@receiver(post_delete, sender=Profile)
def on_profile_deleted(sender, instance, **kwargs):
    _invalidate_contributor_caches(instance.user_id)


# ---------------------------------------------------------------------------
# User signals (first_name / last_name shown in ResourceUploaderSerializer)
# ---------------------------------------------------------------------------

@receiver(pre_save, sender=User)
def track_user_contributor_changes(sender, instance, update_fields=None, **kwargs):
    if update_fields is not None and not (
        set(update_fields) & {"first_name", "last_name"}
    ):
        instance._contributor_fields_changed = False
        return

    if not instance.pk:
        instance._contributor_fields_changed = False
        return

    old = (
        User.objects.filter(pk=instance.pk)
        .values("first_name", "last_name")
        .first()
    )
    if not old:
        instance._contributor_fields_changed = False
        return

    instance._contributor_fields_changed = (
        old["first_name"] != instance.first_name
        or old["last_name"] != instance.last_name
    )


@receiver(post_save, sender=User)
def on_user_saved(sender, instance, **kwargs):
    if getattr(instance, "_contributor_fields_changed", False):
        _invalidate_contributor_caches(instance.pk)
