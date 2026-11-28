import io
import logging
import os
import re
from typing import Optional, List, Dict, Any
import requests
from django.utils.text import slugify
from django.db.models import Q, Count

from courses.models import (
    Course,
    Stream,
    Year,
    Subject,
    EducationalYear,
    Resource,
    SpecialPage,
)
from .blog_operations import get_default_author

logger = logging.getLogger(__name__)

FRONTEND_SITE_URL = os.getenv("FRONTEND_SITE_URL", "https://gyanaangan.in").rstrip("/")
API_BASE_URL = os.getenv("API_BASE_URL", "https://api.gyanaangan.in").rstrip("/")

VALID_RESOURCE_TYPES = {choice[0]: choice[1] for choice in Resource.RESOURCE_TYPE_CHOICES}
RESOURCE_TYPE_ALIASES = {
    "note": Resource.NOTES,
    "notes": Resource.NOTES,
    "pyq": Resource.PYQ,
    "pyqs": Resource.PYQ,
    "previous year question": Resource.PYQ,
    "previous_year_question": Resource.PYQ,
    "lab manual": Resource.LAB_MANUAL,
    "lab_manual": Resource.LAB_MANUAL,
    "lab-manual": Resource.LAB_MANUAL,
    "lab": Resource.LAB_MANUAL,
    "video": Resource.VIDEO,
    "videos": Resource.VIDEO,
    "youtube": Resource.VIDEO,
    "image": Resource.IMAGE,
    "images": Resource.IMAGE,
    "pdf": Resource.PDF,
    "pdfs": Resource.PDF,
}

VALID_PRIVACY_VALUES = {choice[0] for choice in Resource.RESOURCE_PRIVACY_CHOICES}
VALID_EXAM_TYPES = {choice[0]: choice[1] for choice in Resource.EXAM_TYPE_CHOICES}
EXAM_TYPE_ALIASES = {
    "semester": Resource.EXAM_TYPE_SEMESTER,
    "sem": Resource.EXAM_TYPE_SEMESTER,
    "end sem": Resource.EXAM_TYPE_SEMESTER,
    "end-sem": Resource.EXAM_TYPE_SEMESTER,
    "end_sem": Resource.EXAM_TYPE_SEMESTER,
    "end semester": Resource.EXAM_TYPE_SEMESTER,
    "university": Resource.EXAM_TYPE_SEMESTER,
    "sessional": Resource.EXAM_TYPE_SESSIONAL,
    "mid sem": Resource.EXAM_TYPE_SESSIONAL,
    "mid-sem": Resource.EXAM_TYPE_SESSIONAL,
    "mid_sem": Resource.EXAM_TYPE_SESSIONAL,
    "internal": Resource.EXAM_TYPE_SESSIONAL,
}


def _normalize_exam_type(exam_type: Optional[str]) -> Optional[str]:
    if exam_type is None or not str(exam_type).strip():
        return None
    key = str(exam_type).strip().lower()
    if key in ("none", "null", "clear"):
        return None
    normalized = EXAM_TYPE_ALIASES.get(key)
    if not normalized:
        raise ValueError(
            f"Invalid exam_type '{exam_type}'. Valid options for PYQs: {list(VALID_EXAM_TYPES.keys())}"
        )
    return normalized


def _normalize_resource_type(resource_type: str) -> str:
    if not resource_type or not resource_type.strip():
        raise ValueError(
            f"resource_type is required. Valid options: {list(VALID_RESOURCE_TYPES.keys())}"
        )
    key = resource_type.strip().lower()
    normalized = RESOURCE_TYPE_ALIASES.get(key)
    if not normalized:
        raise ValueError(
            f"Invalid resource_type '{resource_type}'. Valid options: {list(VALID_RESOURCE_TYPES.keys())}"
        )
    return normalized


def _normalize_privacy(privacy: Optional[List[str]]) -> List[str]:
    if not privacy:
        return ["view"]
    cleaned = []
    for item in privacy:
        val = (item or "").strip().lower()
        if val not in VALID_PRIVACY_VALUES:
            raise ValueError(
                f"Invalid privacy option '{item}'. Valid options: {sorted(VALID_PRIVACY_VALUES)}"
            )
        if val not in cleaned:
            cleaned.append(val)
    return cleaned or ["view"]


def _normalize_status(status: Optional[str], default: str = "draft") -> str:
    if status is None:
        return default
    st = status.strip().lower()
    if st in ("published", "publish", "live"):
        return "published"
    if st in ("draft", "drafts", "unpublished"):
        return "draft"
    raise ValueError("Invalid status. Use 'published' or 'draft'.")


def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html or "")
    return " ".join(text.split())


def _resolve_course(identifier: Optional[str]) -> Optional[Course]:
    if not identifier:
        return None
    val = str(identifier).strip()
    if val.isdigit():
        obj = Course.objects.filter(id=int(val)).first()
        if obj:
            return obj
    return (
        Course.objects.filter(slug__iexact=val).first()
        or Course.objects.filter(name__iexact=val).first()
        or Course.objects.filter(abbreviation__iexact=val).first()
        or Course.objects.filter(common_name__iexact=val).first()
        or Course.objects.filter(name__icontains=val).first()
    )


def _resolve_stream(identifier: Optional[str], course_obj: Optional[Course] = None) -> Optional[Stream]:
    if not identifier:
        return None
    val = str(identifier).strip()
    qs = Stream.objects.all()
    if course_obj:
        qs = qs.filter(courses=course_obj)
    if val.isdigit():
        obj = qs.filter(id=int(val)).first()
        if obj:
            return obj
    return (
        qs.filter(slug__iexact=val).first()
        or qs.filter(name__iexact=val).first()
        or qs.filter(abbreviation__iexact=val).first()
        or qs.filter(common_name__iexact=val).first()
        or qs.filter(name__icontains=val).first()
    )


def _resolve_year(identifier: Optional[str]) -> Optional[Year]:
    if not identifier:
        return None
    val = str(identifier).strip()
    if val.isdigit():
        num = int(val)
        # Try matching year number first (e.g., '1', '2', '3', '4'), then pk
        obj = Year.objects.filter(year=num).first() or Year.objects.filter(id=num).first()
        if obj:
            return obj
    return (
        Year.objects.filter(slug__iexact=val).first()
        or Year.objects.filter(name__iexact=val).first()
        or Year.objects.filter(name__icontains=val).first()
    )


def _resolve_educational_year(identifier: Optional[str]) -> Optional[EducationalYear]:
    if not identifier:
        return None
    val = str(identifier).strip()
    if val.isdigit():
        obj = EducationalYear.objects.filter(id=int(val)).first()
        if obj:
            return obj
    return (
        EducationalYear.objects.filter(name__iexact=val).first()
        or EducationalYear.objects.filter(name__icontains=val).first()
    )


def _resolve_subject(
    identifier: str,
    course: Optional[str] = None,
    stream: Optional[str] = None,
    year: Optional[str] = None,
) -> Subject:
    if not identifier or not str(identifier).strip():
        raise ValueError("subject identifier (id, slug, or name) is required.")

    val = str(identifier).strip()
    qs = Subject.objects.all()

    course_obj = _resolve_course(course) if course else None
    stream_obj = _resolve_stream(stream, course_obj=course_obj) if stream else None
    year_obj = _resolve_year(year) if year else None

    if course_obj:
        qs = qs.filter(stream__courses=course_obj)
    if stream_obj:
        qs = qs.filter(stream=stream_obj)
    if year_obj:
        qs = qs.filter(years=year_obj)
    qs = qs.distinct()

    if val.isdigit():
        obj = qs.filter(id=int(val)).first() or Subject.objects.filter(id=int(val)).first()
        if obj:
            return obj

    obj = (
        qs.filter(slug__iexact=val).first()
        or qs.filter(name__iexact=val).first()
        or qs.filter(abbreviation__iexact=val).first()
    )
    if obj:
        return obj

    matches = list(qs.filter(Q(name__icontains=val) | Q(common_name__icontains=val))[:5])
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        options = [f"{m.id}: {m.name} (slug='{m.slug}')" for m in matches]
        raise ValueError(
            f"Multiple subjects matched '{identifier}'. Please specify the exact subject ID or slug: {options}"
        )

    raise ValueError(
        f"Subject '{identifier}' not found"
        + (f" for filters (course={course}, stream={stream}, year={year})" if (course or stream or year) else "")
        + ". Call list_subjects first to inspect valid subject IDs and slugs."
    )


def _get_resource_urls(resource: Resource) -> Dict[str, Any]:
    direct_url = f"{FRONTEND_SITE_URL}/resources/{resource.slug}" if resource.slug else None
    nested_urls = []
    if resource.subject and resource.slug:
        special_pages = (
            SpecialPage.objects.filter(
                course__streams__subjects=resource.subject,
                stream__subjects=resource.subject,
                year__subjects=resource.subject,
            )
            .select_related("course", "stream", "year")
            .distinct()
        )
        for sp in special_pages:
            if sp.course and sp.stream and sp.year:
                nested_urls.append(
                    f"{FRONTEND_SITE_URL}/{sp.course.slug}/{sp.stream.slug}/{sp.year.slug}/{resource.subject.slug}/{resource.slug}"
                )
    return {
        "url": direct_url,
        "nested_urls": sorted(list(set(nested_urls))),
    }


def _resolve_file_url(file_field) -> Optional[str]:
    if not file_field or not getattr(file_field, "name", None):
        return None
    try:
        url = file_field.url
        if not url:
            return None
        if url.startswith("://"):
            return f"https{url}"
        if url.startswith("//"):
            return f"https:{url}"
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return f"{API_BASE_URL}{url}"
    except Exception as exc:
        logger.warning("Failed to resolve storage URL for '%s': %s", getattr(file_field, "name", ""), exc)
        return None


def serialize_resource(resource: Resource, include_content: bool = False) -> Dict[str, Any]:
    urls = _get_resource_urls(resource)
    subject = resource.subject
    subject_info = None
    if subject:
        subject_info = {
            "id": subject.id,
            "name": subject.name,
            "slug": subject.slug,
            "streams": [s.name for s in subject.stream.all()],
            "years": [y.name or f"Year {y.year}" for y in subject.years.all()],
        }

    privacy_list = list(resource.privacy) if resource.privacy else []
    file_url = _resolve_file_url(resource.file)

    data = {
        "id": resource.id,
        "name": resource.name,
        "slug": resource.slug,
        "resource_type": resource.resource_type,
        "resource_type_display": resource.get_resource_type_display(),
        "exam_type": resource.exam_type,
        "exam_type_display": resource.get_exam_type_display() if resource.exam_type else None,
        "status": resource.status,
        "privacy": privacy_list,
        "subject": subject_info,
        "educational_year": resource.educational_year.name if resource.educational_year else None,
        "educational_year_id": resource.educational_year_id,
        "uploaded_by": (
            resource.uploaded_by.get_full_name() or resource.uploaded_by.username
            if resource.uploaded_by
            else None
        ),
        "has_content": bool(resource.content and resource.content.strip()),
        "has_file": bool(resource.file and resource.file.name),
        "file_name": os.path.basename(resource.file.name) if resource.file and resource.file.name else None,
        "file_url": file_url,
        "resource_link": resource.resource_link,
        "embed_link": resource.embed_link,
        "description": resource.description or "",
        "url": urls["url"],
        "nested_urls": urls["nested_urls"],
        "created_at": resource.created_at.strftime("%Y-%m-%d %H:%M") if resource.created_at else None,
        "updated_at": resource.updated_at.strftime("%Y-%m-%d %H:%M") if resource.updated_at else None,
    }

    if include_content:
        data["content"] = resource.content or ""
        data["word_count"] = len(_strip_html(resource.content or "").split()) if resource.content else 0
        data["meta_description"] = resource.meta_description or ""
        data["keywords"] = resource.keywords or ""

    return data


def list_academic_catalog() -> Dict[str, Any]:
    """
    Returns the complete academic hierarchy (Courses -> Streams -> Years),
    Educational Years, and valid Resource options so the AI agent can always
    select exact valid values before creating/updating resources.
    """
    courses_data = []
    courses = Course.objects.prefetch_related("streams__years", "years").order_by("name")
    for course in courses:
        streams_data = []
        for stream in course.streams.all().order_by("name"):
            streams_data.append({
                "id": stream.id,
                "name": stream.name,
                "slug": stream.slug,
                "abbreviation": stream.abbreviation,
                "status": stream.status,
                "years": [
                    {"id": y.id, "year": y.year, "name": y.name or f"Year {y.year}", "slug": y.slug}
                    for y in stream.years.all().order_by("year")
                ],
            })
        courses_data.append({
            "id": course.id,
            "name": course.name,
            "slug": course.slug,
            "abbreviation": course.abbreviation,
            "status": course.status,
            "streams": streams_data,
        })

    years_data = [
        {"id": y.id, "year": y.year, "name": y.name or f"Year {y.year}", "slug": y.slug, "status": y.status}
        for y in Year.objects.all().order_by("year")
    ]
    edu_years_data = [
        {"id": ey.id, "name": ey.name, "status": ey.status}
        for ey in EducationalYear.objects.all().order_by("-name")
    ]

    return {
        "courses": courses_data,
        "years": years_data,
        "educational_years": edu_years_data,
        "valid_resource_types": [
            {"value": k, "label": v} for k, v in Resource.RESOURCE_TYPE_CHOICES
        ],
        "valid_exam_types": [
            {"value": k, "label": v} for k, v in Resource.EXAM_TYPE_CHOICES
        ],
        "valid_privacy_options": [
            {"value": k, "label": v} for k, v in Resource.RESOURCE_PRIVACY_CHOICES
        ],
        "valid_statuses": ["published", "draft"],
    }


def list_subjects(
    course: Optional[str] = None,
    stream: Optional[str] = None,
    year: Optional[str] = None,
    search: Optional[str] = None,
    status: Optional[str] = "all",
    limit: int = 30,
    offset: int = 0,
) -> Dict[str, Any]:
    """List and filter subjects by course, stream, year, and search keyword."""
    qs = Subject.objects.prefetch_related("stream__courses", "years").annotate(
        resource_count=Count("resources", distinct=True)
    )

    if status:
        st = status.lower().strip()
        if st in ("published", "publish", "live"):
            qs = qs.filter(status="published")
        elif st in ("draft", "drafts"):
            qs = qs.filter(status="draft")

    if course:
        course_obj = _resolve_course(course)
        if not course_obj:
            return {"error": f"Course '{course}' not found. Call list_academic_catalog to see valid courses."}
        qs = qs.filter(stream__courses=course_obj)

    if stream:
        stream_obj = _resolve_stream(stream)
        if not stream_obj:
            return {"error": f"Stream '{stream}' not found. Call list_academic_catalog to see valid streams."}
        qs = qs.filter(stream=stream_obj)

    if year:
        year_obj = _resolve_year(year)
        if not year_obj:
            return {"error": f"Year '{year}' not found. Call list_academic_catalog to see valid years."}
        qs = qs.filter(years=year_obj)

    if search:
        qs = qs.filter(
            Q(name__icontains=search)
            | Q(slug__icontains=search)
            | Q(abbreviation__icontains=search)
            | Q(common_name__icontains=search)
        )

    qs = qs.distinct().order_by("name")
    total_matching = qs.count()
    limit = min(max(1, limit), 100)
    offset = max(0, offset)
    subjects = list(qs[offset:offset + limit])

    items = []
    for subj in subjects:
        course_names = sorted(
            {c.name for st in subj.stream.all() for c in st.courses.all()}
        )
        items.append({
            "id": subj.id,
            "name": subj.name,
            "slug": subj.slug,
            "abbreviation": subj.abbreviation,
            "common_name": subj.common_name,
            "status": subj.status,
            "courses": course_names,
            "streams": [{"id": s.id, "name": s.name, "slug": s.slug} for s in subj.stream.all()],
            "years": [
                {"id": y.id, "year": y.year, "name": y.name or f"Year {y.year}", "slug": y.slug}
                for y in subj.years.all().order_by("year")
            ],
            "resource_count": subj.resource_count,
            "url": f"{FRONTEND_SITE_URL}/subjects/{subj.slug}",
        })

    return {
        "total_matching_subjects": total_matching,
        "offset": offset,
        "limit": limit,
        "returned_count": len(items),
        "subjects": items,
    }


def list_resources(
    subject: Optional[str] = None,
    course: Optional[str] = None,
    stream: Optional[str] = None,
    year: Optional[str] = None,
    resource_type: Optional[str] = None,
    exam_type: Optional[str] = None,
    educational_year: Optional[str] = None,
    status: Optional[str] = "all",
    search: Optional[str] = None,
    has_content: Optional[bool] = None,
    sort_by: str = "updated_at",
    order: str = "desc",
    limit: int = 20,
    offset: int = 0,
) -> Dict[str, Any]:
    """Scan and filter academic resources across subjects, courses, streams, and years."""
    qs = Resource.objects.select_related(
        "subject", "educational_year", "uploaded_by"
    ).prefetch_related("subject__stream", "subject__years")
    total_in_db = qs.count()

    if status:
        st = status.lower().strip()
        if st in ("published", "publish", "live"):
            qs = qs.filter(status="published")
        elif st in ("draft", "drafts"):
            qs = qs.filter(status="draft")

    if subject:
        subject_obj = _resolve_subject(subject, course=course, stream=stream, year=year)
        qs = qs.filter(subject=subject_obj)
    else:
        if course:
            course_obj = _resolve_course(course)
            if not course_obj:
                return {"error": f"Course '{course}' not found."}
            qs = qs.filter(subject__stream__courses=course_obj)
        if stream:
            stream_obj = _resolve_stream(stream)
            if not stream_obj:
                return {"error": f"Stream '{stream}' not found."}
            qs = qs.filter(subject__stream=stream_obj)
        if year:
            year_obj = _resolve_year(year)
            if not year_obj:
                return {"error": f"Year '{year}' not found."}
            qs = qs.filter(subject__years=year_obj)

    if resource_type:
        qs = qs.filter(resource_type=_normalize_resource_type(resource_type))

    if exam_type:
        norm_exam = _normalize_exam_type(exam_type)
        if norm_exam:
            qs = qs.filter(exam_type=norm_exam)

    if educational_year:
        ey_obj = _resolve_educational_year(educational_year)
        if not ey_obj:
            return {"error": f"Educational year '{educational_year}' not found."}
        qs = qs.filter(educational_year=ey_obj)

    if search:
        qs = qs.filter(
            Q(name__icontains=search)
            | Q(slug__icontains=search)
            | Q(description__icontains=search)
            | Q(content__icontains=search)
            | Q(subject__name__icontains=search)
        )

    if has_content is True:
        qs = qs.exclude(content__isnull=True).exclude(content__exact="")
    elif has_content is False:
        qs = qs.filter(Q(content__isnull=True) | Q(content__exact=""))

    sort_fields = {
        "updated_at": "updated_at",
        "created_at": "created_at",
        "name": "name",
    }
    field = sort_fields.get(sort_by, "updated_at")
    prefix = "-" if (order or "desc").lower() == "desc" else ""
    qs = qs.distinct().order_by(f"{prefix}{field}")

    total_matching = qs.count()
    limit = min(max(1, limit), 50)
    offset = max(0, offset)
    resources = list(qs[offset:offset + limit])

    return {
        "total_matching_resources": total_matching,
        "total_in_database": total_in_db,
        "offset": offset,
        "limit": limit,
        "returned_count": len(resources),
        "resources": [serialize_resource(r, include_content=False) for r in resources],
    }


def _find_resource(identifier: str) -> Optional[Resource]:
    val = str(identifier).strip()
    qs = Resource.objects.select_related(
        "subject", "educational_year", "uploaded_by"
    ).prefetch_related("subject__stream", "subject__years")
    if val.isdigit():
        obj = qs.filter(id=int(val)).first()
        if obj:
            return obj
    return qs.filter(slug__iexact=val).first() or qs.filter(name__iexact=val).first()


def get_resource_by_id_or_slug(identifier: str, include_content: bool = True) -> Optional[Dict[str, Any]]:
    resource = _find_resource(identifier)
    if not resource:
        return None
    return serialize_resource(resource, include_content=include_content)


def create_resource(
    name: str,
    subject: str,
    resource_type: str = "notes",
    exam_type: Optional[str] = None,
    content: Optional[str] = None,
    resource_link: Optional[str] = None,
    embed_link: Optional[str] = None,
    educational_year: Optional[str] = None,
    privacy: Optional[List[str]] = None,
    status: str = "draft",
    description: Optional[str] = None,
    meta_description: Optional[str] = None,
    keywords: Optional[str] = None,
    course: Optional[str] = None,
    stream: Optional[str] = None,
    year: Optional[str] = None,
    uploaded_by_email: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a new academic resource (rich-text HTML content, link, or YouTube embed)."""
    if not name or not name.strip():
        raise ValueError("Resource 'name' is required.")

    clean_content = (content or "").strip() or None
    clean_resource_link = (resource_link or "").strip() or None
    clean_embed_link = (embed_link or "").strip() or None

    if not any([clean_content, clean_resource_link, clean_embed_link]):
        raise ValueError(
            "At least one resource source is required: 'content' (rich text HTML), 'resource_link', or 'embed_link'."
        )

    norm_type = _normalize_resource_type(resource_type)
    norm_exam_type = _normalize_exam_type(exam_type) if norm_type == Resource.PYQ else None
    norm_privacy = _normalize_privacy(privacy)
    norm_status = _normalize_status(status, default="draft")
    subject_obj = _resolve_subject(subject, course=course, stream=stream, year=year)

    edu_year_obj = None
    if educational_year:
        edu_year_obj = _resolve_educational_year(educational_year)
        if not edu_year_obj:
            raise ValueError(
                f"Educational year '{educational_year}' not found. Call list_academic_catalog to see valid educational_years."
            )

    uploader = get_default_author(uploaded_by_email)

    # Generate guaranteed-unique slug
    base_slug = slugify(name.strip()) or "resource"
    slug = base_slug
    counter = 1
    while Resource.objects.filter(slug=slug).exists():
        slug = f"{base_slug}-{counter}"
        counter += 1

    clean_desc = (description or "").strip()
    if not clean_desc and clean_content:
        plain = _strip_html(clean_content)
        clean_desc = plain[:250] + "..." if len(plain) > 250 else plain

    clean_meta = (meta_description or clean_desc or f"{name.strip()} - {subject_obj.name}")[:160]

    resource = Resource.objects.create(
        name=name.strip(),
        slug=slug,
        resource_type=norm_type,
        exam_type=norm_exam_type,
        privacy=norm_privacy,
        content=clean_content,
        resource_link=clean_resource_link,
        embed_link=clean_embed_link,
        subject=subject_obj,
        educational_year=edu_year_obj,
        uploaded_by=uploader,
        status=norm_status,
        description=clean_desc,
        meta_description=clean_meta,
        keywords=(keywords or "")[:200],
    )

    return serialize_resource(resource, include_content=True)


def update_resource(
    identifier: str,
    name: Optional[str] = None,
    subject: Optional[str] = None,
    resource_type: Optional[str] = None,
    exam_type: Optional[str] = None,
    content: Optional[str] = None,
    resource_link: Optional[str] = None,
    embed_link: Optional[str] = None,
    educational_year: Optional[str] = None,
    privacy: Optional[List[str]] = None,
    status: Optional[str] = None,
    description: Optional[str] = None,
    meta_description: Optional[str] = None,
    keywords: Optional[str] = None,
    course: Optional[str] = None,
    stream: Optional[str] = None,
    year: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update fields (including rich-text HTML content) on an existing academic resource."""
    resource = _find_resource(identifier)
    if not resource:
        return None

    if name is not None and name.strip():
        resource.name = name.strip()
    if subject is not None:
        resource.subject = _resolve_subject(subject, course=course, stream=stream, year=year)
    if resource_type is not None:
        resource.resource_type = _normalize_resource_type(resource_type)
    if exam_type is not None:
        resource.exam_type = _normalize_exam_type(exam_type) if resource.resource_type == Resource.PYQ else None
    if content is not None:
        resource.content = content
    if resource_link is not None:
        resource.resource_link = resource_link.strip() or None
    if embed_link is not None:
        resource.embed_link = embed_link.strip() or None
    if educational_year is not None:
        if educational_year.strip() == "":
            resource.educational_year = None
        else:
            ey_obj = _resolve_educational_year(educational_year)
            if not ey_obj:
                raise ValueError(f"Educational year '{educational_year}' not found.")
            resource.educational_year = ey_obj
    if privacy is not None:
        resource.privacy = _normalize_privacy(privacy)
    if status is not None:
        resource.status = _normalize_status(status)
    if description is not None:
        resource.description = description
    if meta_description is not None:
        resource.meta_description = meta_description[:160]
    if keywords is not None:
        resource.keywords = keywords[:200]

    # Ensure resource still has at least one content source
    if not any([resource.file, resource.embed_link, resource.resource_link, (resource.content or "").strip()]):
        raise ValueError(
            "Resource must retain at least one source: file, content, resource_link, or embed_link."
        )

    resource.save()
    return serialize_resource(resource, include_content=True)


def append_to_resource_content(
    identifier: str,
    content_to_append: str,
    heading: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Append a new HTML section to an existing resource's rich-text content."""
    resource = _find_resource(identifier)
    if not resource:
        return None

    addition = content_to_append or ""
    if heading:
        addition = f"\n<h2>{heading.strip()}</h2>\n{addition}"

    existing = (resource.content or "").rstrip()
    resource.content = f"{existing}\n{addition}".strip() if existing else addition.strip()
    resource.save()
    return serialize_resource(resource, include_content=True)


def publish_resource(identifier: str) -> Optional[Dict[str, Any]]:
    resource = _find_resource(identifier)
    if not resource:
        return None
    resource.status = "published"
    resource.save()
    return serialize_resource(resource, include_content=False)


def unpublish_resource(identifier: str) -> Optional[Dict[str, Any]]:
    resource = _find_resource(identifier)
    if not resource:
        return None
    resource.status = "draft"
    resource.save()
    return serialize_resource(resource, include_content=False)


def delete_resource(identifier: str) -> bool:
    resource = _find_resource(identifier)
    if not resource:
        return False
    resource.delete()
    return True


def extract_resource_pdf_text(
    identifier: str,
    start_page: int = 1,
    end_page: Optional[int] = None,
    max_chars: int = 30000,
) -> Optional[Dict[str, Any]]:
    """
    Extracts text from a resource's PDF file (`resource.file` via presigned S3 `file_url`
    with direct storage fallback, or external `resource_link`) using pypdf.
    Always returns the presigned `file_url` as well.
    """
    from pypdf import PdfReader

    resource = _find_resource(identifier)
    if not resource:
        return None

    file_url = _resolve_file_url(resource.file)
    pdf_bytes = None
    source_used = None
    fetch_errors = []

    # 1. Primary: fetch from presigned S3 file_url (same URL returned in list_resources/get_resource)
    if file_url:
        try:
            resp = requests.get(file_url, timeout=30)
            resp.raise_for_status()
            pdf_bytes = resp.content
            source_used = "file_url"
        except Exception as exc:
            logger.warning("HTTP fetch failed for file_url on resource %s: %s", resource.id, exc)
            fetch_errors.append(f"file_url fetch failed: {exc}")

    # 2. Fallback: direct Django storage open on resource.file
    if pdf_bytes is None and resource.file and resource.file.name:
        try:
            with resource.file.open("rb") as f:
                pdf_bytes = f.read()
            source_used = "file"
        except Exception as exc:
            logger.warning("Direct storage open failed for file on resource %s: %s", resource.id, exc)
            fetch_errors.append(f"storage open failed: {exc}")

    # 3. Fallback: external resource_link
    if pdf_bytes is None and resource.resource_link:
        try:
            resp = requests.get(resource.resource_link, timeout=30)
            resp.raise_for_status()
            pdf_bytes = resp.content
            source_used = "resource_link"
        except Exception as exc:
            fetch_errors.append(f"resource_link fetch failed: {exc}")

    if not pdf_bytes:
        err_detail = "; ".join(fetch_errors) if fetch_errors else "This resource has no attached PDF file or downloadable resource_link."
        return {
            "error": err_detail,
            "id": resource.id,
            "name": resource.name,
            "slug": resource.slug,
            "has_file": bool(resource.file and resource.file.name),
            "file_url": file_url,
            "resource_link": resource.resource_link,
            "has_content": bool(resource.content and resource.content.strip()),
        }

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception as e:
        return {
            "error": f"Attached file could not be parsed as a PDF: {str(e)}",
            "id": resource.id,
            "name": resource.name,
            "slug": resource.slug,
            "file_url": file_url,
        }

    total_pages = len(reader.pages)
    start_idx = max(1, start_page)
    default_end = min(total_pages, start_idx + 19)  # Up to 20 pages per call by default
    end_idx = min(total_pages, end_page if end_page is not None else default_end)
    if end_idx < start_idx and total_pages > 0:
        end_idx = start_idx

    chunks = []
    total_chars = 0
    truncated = False
    for page_num in range(start_idx, end_idx + 1):
        try:
            page_text = (reader.pages[page_num - 1].extract_text() or "").strip()
        except Exception:
            page_text = ""
        block = f"--- Page {page_num} ---\n{page_text}"
        if total_chars + len(block) > max_chars:
            remaining = max(0, max_chars - total_chars)
            if remaining > 0:
                chunks.append(block[:remaining])
            truncated = True
            break
        chunks.append(block)
        total_chars += len(block)

    combined_text = "\n\n".join(chunks)
    meaningful_chars = len(re.sub(r"--- Page \d+ ---|\s+", "", combined_text))
    is_scanned_pdf = total_pages > 0 and meaningful_chars < 40

    return {
        "id": resource.id,
        "name": resource.name,
        "slug": resource.slug,
        "source_used": source_used,
        "file_url": file_url,
        "resource_link": resource.resource_link,
        "total_pages": total_pages,
        "page_range": [start_idx, end_idx] if total_pages > 0 else [],
        "truncated": truncated,
        "is_scanned_pdf": is_scanned_pdf,
        "note": (
            "Little or no selectable text was extracted; this PDF appears to be scanned/image-based. "
            "Use file_url for vision/OCR."
            if is_scanned_pdf
            else None
        ),
        "extracted_text": combined_text,
    }


def get_resource_stats() -> Dict[str, Any]:
    total = Resource.objects.count()
    published = Resource.objects.filter(status="published").count()
    drafts = Resource.objects.filter(status="draft").count()
    by_type = list(
        Resource.objects.values("resource_type")
        .annotate(count=Count("id"))
        .order_by("-count")
    )
    return {
        "total_resources": total,
        "published_resources": published,
        "draft_resources": drafts,
        "total_courses": Course.objects.count(),
        "total_subjects": Subject.objects.count(),
        "by_resource_type": by_type,
    }
