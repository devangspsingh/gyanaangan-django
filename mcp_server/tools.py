from typing import Optional, List, Dict, Any
from pydantic import Field
from asgiref.sync import sync_to_async
from mcp.server.mcpserver import MCPServer
from . import blog_operations, analytics_operations, resource_operations, audit

def register_tools(server: MCPServer):
    """Register all blog, academic resource, analytics, and audit tools on the MCPServer instance."""

    async def _audit(
        tool_name: str,
        action: str,
        entity_type: str,
        arguments: Dict[str, Any],
        result: Optional[Dict[str, Any]] = None,
        before_snapshot: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        fallback_identifier: str = "",
    ):
        await sync_to_async(audit.log_mcp_action)(
            tool_name=tool_name,
            action=action,
            entity_type=entity_type,
            arguments=arguments,
            result=result,
            before_snapshot=before_snapshot,
            error=error,
            fallback_identifier=fallback_identifier,
        )

    @server.tool()
    async def list_blog_posts(
        status: Optional[str] = Field(default="all", description="Filter by post status ('all', 'published', or 'draft'). Default is 'all'."),
        category: Optional[str] = Field(default=None, description="Optional category name or slug to filter (e.g. 'Technology', 'AI', 'AKTU-Guides', 'Trading')."),
        search: Optional[str] = Field(default=None, description="Keyword to search across title, content, excerpt, and tags."),
        time_filter: Optional[str] = Field(default=None, description="Quick time window filter ('today', 'yesterday', 'this_week', 'this_month', 'last_30_days', 'older')."),
        days_ago: Optional[int] = Field(default=None, description="Number of days to look back for updated posts (e.g. 7 for posts modified in last 7 days)."),
        sort_by: str = Field(default="updated_at", description="Sort field ('updated_at', 'publish_date', 'created_at', 'view_count', 'title'). Default is 'updated_at'."),
        order: str = Field(default="desc", description="Sort direction ('desc' for newest first, 'asc' for oldest first). Default is 'desc'."),
        limit: int = Field(default=15, description="Number of posts to return (1-50, default 15)."),
        offset: int = Field(default=0, description="Starting index for pagination (default 0).")
    ) -> Dict[str, Any]:
        """Scan, filter, and search GyanAangan blog posts by status, category, date, or keyword."""
        return await sync_to_async(blog_operations.list_posts)(
            status=status,
            category=category,
            search=search,
            time_filter=time_filter,
            days_ago=days_ago,
            sort_by=sort_by,
            order=order,
            limit=limit,
            offset=offset
        )

    @server.tool()
    async def get_blog_post(
        identifier: str = Field(description="The blog post ID (e.g. '55') or slug (e.g. 'aktu-btech-1st-year-syllabus-2026-27').")
    ) -> Dict[str, Any]:
        """Retrieve full details of a specific blog post including entire body content and SEO metadata."""
        post = await sync_to_async(blog_operations.get_post_by_id_or_slug)(identifier, include_content=True)
        if not post:
            return {"error": f"Blog post '{identifier}' not found."}
        return post

    @server.tool()
    async def create_blog_post(
        title: str = Field(description="The title of the blog post."),
        content: str = Field(
            description=(
                "The full content of the blog post. "
                "CRITICAL: Content MUST ALWAYS be provided in clean, semantic HTML format "
                "(e.g. using <p>, <h2>, <h3>, <ul>, <ol>, <li>, <blockquote>, <code>, <pre>, <strong>, <em>, <a>, <table>). "
                "NEVER provide raw markdown."
            )
        ),
        category: Optional[str] = Field(default=None, description="The category name or slug (e.g. 'Technology', 'Exams'). Auto-created if it does not exist."),
        tags: Optional[List[str]] = Field(default=None, description="List of tags for discovery (e.g. ['AKTU', 'Syllabus', 'BTech'])."),
        status: str = Field(default="draft", description="Post status: 'published' (or 'publish') to publish directly live immediately, or 'draft' to save as an unpublished draft (defaults to 'draft'). Direct publishing is fully supported."),
        excerpt: Optional[str] = Field(default=None, description="Short summary (max 500 chars). Auto-extracted from content if omitted."),
        meta_description: Optional[str] = Field(default=None, description="SEO meta description (max 160 chars)."),
        keywords: Optional[str] = Field(default=None, description="SEO keywords (comma-separated)."),
        is_featured: bool = Field(default=False, description="Whether this post is featured on the homepage."),
        featured_image_url: Optional[str] = Field(default=None, description="Optional public image URL (HTTP/HTTPS) or base64 data URI to download and set as the post's featured cover image."),
        author_email: Optional[str] = Field(default=None, description="Optional author email/username to assign as author. Defaults to DEFAULT_AUTHOR_EMAIL or primary superuser.")
    ) -> Dict[str, Any]:
        """Create a new blog post on GyanAangan. Can be saved as draft or published directly to the live site.

        DIRECT PUBLISHING:
        You can publish directly to the live site immediately by setting status='published'.
        Direct publishing is fully authorized and supported. When the user asks to publish or create a live post,
        set status='published' directly without saving as draft first.

        IMPORTANT FORMATTING RULE FOR CONTENT:
        The 'content' field MUST ALWAYS be provided in clean, semantic HTML format (e.g. using <p>, <h2>, <h3>, <ul>, <ol>, <li>, <blockquote>, <code>, <pre>, <strong>, <em>, <a>, <table>).
        Do NOT output raw, plain Markdown syntax (#, **, -) in 'content'. Always use valid HTML tags.
        """
        args_dict = {
            "title": title, "content": content, "category": category, "tags": tags,
            "status": status, "excerpt": excerpt, "meta_description": meta_description,
            "keywords": keywords, "is_featured": is_featured,
            "featured_image_url": featured_image_url, "author_email": author_email,
        }
        try:
            res = await sync_to_async(blog_operations.create_post)(**args_dict)
            await _audit("create_blog_post", "create", "blog_post", args_dict, result=res)
            return res
        except Exception as e:
            err = f"Failed to create blog post: {str(e)}"
            await _audit("create_blog_post", "create", "blog_post", args_dict, error=err)
            return {"error": err}

    @server.tool()
    async def update_blog_post(
        identifier: str = Field(description="The blog post ID or slug to update."),
        title: Optional[str] = Field(default=None, description="New title (optional)."),
        content: Optional[str] = Field(
            default=None,
            description=(
                "New full content for the post. "
                "CRITICAL: Content MUST ALWAYS be formatted in clean, semantic HTML format "
                "(<p>, <h2>, <h3>, <ul>, <li>, <code>, etc.). NEVER provide raw markdown."
            )
        ),
        category: Optional[str] = Field(default=None, description="New category name or slug (optional)."),
        tags: Optional[List[str]] = Field(default=None, description="New list of tags (optional)."),
        status: Optional[str] = Field(default=None, description="Change status to 'published' (or 'publish') to publish live immediately, or 'draft' (optional)."),
        excerpt: Optional[str] = Field(default=None, description="New short excerpt (optional)."),
        meta_description: Optional[str] = Field(default=None, description="New SEO meta description (optional)."),
        keywords: Optional[str] = Field(default=None, description="New SEO keywords (optional)."),
        is_featured: Optional[bool] = Field(default=None, description="Toggle featured status (optional)."),
        featured_image_url: Optional[str] = Field(default=None, description="Optional new public image URL or base64 data URI to set as featured cover image (or 'remove' to delete).")
    ) -> Dict[str, Any]:
        """Update any fields of an existing blog post on GyanAangan. Can also directly publish a post by setting status='published'.

        IMPORTANT FORMATTING RULE FOR CONTENT:
        If 'content' is provided, it MUST ALWAYS be formatted in clean, semantic HTML (<p>, <h2>, <h3>, <ul>, <li>, <code>, etc.).
        Do NOT output raw markdown.
        """
        args_dict = {
            "identifier": identifier, "title": title, "content": content,
            "category": category, "tags": tags, "status": status,
            "excerpt": excerpt, "meta_description": meta_description,
            "keywords": keywords, "is_featured": is_featured,
            "featured_image_url": featured_image_url,
        }
        before = await sync_to_async(blog_operations.get_post_by_id_or_slug)(identifier, include_content=False)
        try:
            res = await sync_to_async(blog_operations.update_post)(**args_dict)
            if not res:
                err = f"Blog post '{identifier}' not found."
                await _audit("update_blog_post", "update", "blog_post", args_dict, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("update_blog_post", "update", "blog_post", args_dict, result=res, before_snapshot=before)
            return res
        except Exception as e:
            err = f"Failed to update blog post: {str(e)}"
            await _audit("update_blog_post", "update", "blog_post", args_dict, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def set_featured_image(
        identifier: str = Field(description="The blog post ID (e.g. '55') or slug."),
        image_url: str = Field(description="Public image URL (HTTP/HTTPS) or base64 data URI (e.g. 'data:image/jpeg;base64,...'). To remove an existing featured image, pass 'remove' or 'none'.")
    ) -> Dict[str, Any]:
        """Set, update, or remove the featured cover image for a blog post.

        Accepts a public web URL or base64 data URI, downloads/decodes the image, and sets it as the post's featured cover image.
        """
        args_dict = {"identifier": identifier, "image_url": image_url}
        try:
            res = await sync_to_async(blog_operations.set_featured_image)(identifier, image_url)
            if not res:
                err = f"Blog post '{identifier}' not found."
                await _audit("set_featured_image", "update", "blog_post", args_dict, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("set_featured_image", "update", "blog_post", args_dict, result=res)
            return res
        except Exception as e:
            err = f"Failed to set featured image: {str(e)}"
            await _audit("set_featured_image", "update", "blog_post", args_dict, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def append_to_blog_post(
        identifier: str = Field(description="The blog post ID or slug."),
        content_to_append: str = Field(
            description=(
                "The new HTML section/content to append to the end of the post. "
                "CRITICAL: Content MUST ALWAYS be in valid HTML format (e.g. <p>...</p>, <ul>...</ul>). "
                "Do NOT pass raw markdown."
            )
        ),
        heading: Optional[str] = Field(default=None, description="Optional H2 heading text for the new section (e.g. '2026 Update', 'Key Takeaways').")
    ) -> Dict[str, Any]:
        """Append an update, note, or new section to an existing blog post without rewriting its body.

        IMPORTANT FORMATTING RULE FOR CONTENT:
        'content_to_append' MUST ALWAYS be provided in valid HTML format (<p>...</p>, <ul>...</ul>, <blockquote>...</blockquote>).
        """
        args_dict = {"identifier": identifier, "content_to_append": content_to_append, "heading": heading}
        try:
            res = await sync_to_async(blog_operations.append_to_post)(**args_dict)
            if not res:
                err = f"Blog post '{identifier}' not found."
                await _audit("append_to_blog_post", "append", "blog_post", args_dict, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("append_to_blog_post", "append", "blog_post", args_dict, result=res)
            return res
        except Exception as e:
            err = f"Failed to append to blog post: {str(e)}"
            await _audit("append_to_blog_post", "append", "blog_post", args_dict, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def publish_blog_post(identifier: str) -> Dict[str, Any]:
        """Instantly publish a blog post live on GyanAangan.

        Args:
            identifier: The blog post ID or slug to publish.

        Returns:
            The published blog post with live status and publication timestamp.
        """
        try:
            res = await sync_to_async(blog_operations.publish_post)(identifier)
            if not res:
                err = f"Blog post '{identifier}' not found."
                await _audit("publish_blog_post", "publish", "blog_post", {"identifier": identifier}, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("publish_blog_post", "publish", "blog_post", {"identifier": identifier}, result=res)
            return res
        except Exception as e:
            err = f"Failed to publish blog post: {str(e)}"
            await _audit("publish_blog_post", "publish", "blog_post", {"identifier": identifier}, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def revert_to_draft(identifier: str) -> Dict[str, Any]:
        """Revert a published blog post back to draft status.

        Args:
            identifier: The blog post ID or slug to unpublish.

        Returns:
            The updated blog post with draft status.
        """
        try:
            res = await sync_to_async(blog_operations.revert_to_draft)(identifier)
            if not res:
                err = f"Blog post '{identifier}' not found."
                await _audit("revert_to_draft", "unpublish", "blog_post", {"identifier": identifier}, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("revert_to_draft", "unpublish", "blog_post", {"identifier": identifier}, result=res)
            return res
        except Exception as e:
            err = f"Failed to revert post to draft: {str(e)}"
            await _audit("revert_to_draft", "unpublish", "blog_post", {"identifier": identifier}, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def delete_blog_post(identifier: str, confirm: bool = False) -> Dict[str, Any]:
        """Safely delete a blog post from GyanAangan.

        Args:
            identifier: The blog post ID or slug to delete.
            confirm: Must be explicitly True to prevent accidental deletion.

        Returns:
            Confirmation of deletion.
        """
        if not confirm:
            return {"error": "Deletion aborted. Set 'confirm=True' to confirm deletion of this post."}

        before = await sync_to_async(blog_operations.get_post_by_id_or_slug)(identifier, include_content=False)
        try:
            success = await sync_to_async(blog_operations.delete_post)(identifier)
            if not success:
                err = f"Blog post '{identifier}' not found."
                await _audit("delete_blog_post", "delete", "blog_post", {"identifier": identifier, "confirm": confirm}, error=err, fallback_identifier=identifier)
                return {"error": err}
            res = {"status": "success", "message": f"Blog post '{identifier}' was successfully deleted."}
            await _audit("delete_blog_post", "delete", "blog_post", {"identifier": identifier, "confirm": confirm}, result=res, before_snapshot=before, fallback_identifier=identifier)
            return res
        except Exception as e:
            err = f"Failed to delete blog post: {str(e)}"
            await _audit("delete_blog_post", "delete", "blog_post", {"identifier": identifier, "confirm": confirm}, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def list_categories() -> Dict[str, Any]:
        """List all available blog categories and their post counts on GyanAangan.

        Returns:
            A dictionary containing total_categories and the list of categories with name, slug, and post count.
        """
        return await sync_to_async(blog_operations.list_categories)()

    @server.tool()
    async def create_category(name: str) -> Dict[str, Any]:
        """Create a new blog category on GyanAangan.

        Args:
            name: The display name of the category (e.g. 'System Design').

        Returns:
            The created category details.
        """
        try:
            res = await sync_to_async(blog_operations.create_category)(name)
            await _audit("create_category", "create", "category", {"name": name}, result=res)
            return res
        except Exception as e:
            err = f"Failed to create category: {str(e)}"
            await _audit("create_category", "create", "category", {"name": name}, error=err)
            return {"error": err}

    @server.tool()
    async def get_blog_stats() -> Dict[str, Any]:
        """Get high-level summary metrics of all GyanAangan blogs (total, published, drafts, top categories).

        Returns:
            Overview statistics for rapid scanning and status assessment.
        """
        return await sync_to_async(blog_operations.get_blog_stats)()

    @server.tool()
    async def get_blog_views(
        slug: Optional[str] = Field(default=None, description="Optional blog post slug or ID. If provided, returns view counts and live 6h, 24h, 7d breakdown for that post. If omitted, returns ranked top posts."),
        time_window: str = Field(default="all", description="Time window for ranking top posts ('all', '6h', '24h', '7d'). Default is 'all'."),
        limit: int = Field(default=15, description="Number of top blog posts to return when slug is not provided (1-50, default 15).")
    ) -> Dict[str, Any]:
        """Retrieve view metrics and reader statistics for GyanAangan blog posts.

        Allows the AI agent to inspect live and historical blog performance, check individual post 6h/24h/7d counts,
        and find trending articles on the platform.
        """
        return await sync_to_async(analytics_operations.get_blog_views_analytics)(
            slug=slug, time_window=time_window, limit=limit
        )

    @server.tool()
    async def get_resource_views(
        slug: Optional[str] = Field(default=None, description="Optional resource slug or ID. If provided, returns views, downloads, and 6h/24h/7d breakdown for that resource. If omitted, returns top resources."),
        resource_type: Optional[str] = Field(default=None, description="Optional filter by resource type (e.g. 'notes', 'pyq', 'lab manual', 'pdf')."),
        limit: int = Field(default=15, description="Number of top resources to return when slug is omitted (1-50, default 15).")
    ) -> Dict[str, Any]:
        """Retrieve view, download, and student engagement metrics for educational resources on GyanAangan.

        Allows the AI agent to analyze which notes, question papers, and study materials are most downloaded and viewed.
        """
        return await sync_to_async(analytics_operations.get_resource_views_analytics)(
            slug=slug, resource_type=resource_type, limit=limit
        )

    # =========================================================================
    # ACADEMIC RESOURCES & CATALOG TOOLS (Study Materials — NOT Blog Posts)
    # =========================================================================

    @server.tool()
    async def list_academic_catalog() -> Dict[str, Any]:
        """List all Courses (with Streams and Years), Educational Years, and valid Resource options (resource_type, privacy, status).

        USE THIS FIRST before creating or filtering academic resources so you pick exact valid course, stream, year,
        educational_year, resource_type, and privacy values. (For academic study materials only — NOT blog posts.)
        """
        return await sync_to_async(resource_operations.list_academic_catalog)()

    @server.tool()
    async def list_subjects(
        course: Optional[str] = Field(default=None, description="Optional course ID, slug, or name (e.g. 'b-tech', 'B.Tech', 'bsc')."),
        stream: Optional[str] = Field(default=None, description="Optional stream/branch ID, slug, or name (e.g. 'cs', 'Computer Science', 'it')."),
        year: Optional[str] = Field(default=None, description="Optional academic year ID, slug, name, or number (e.g. '4th-yr', '4th Year', '4')."),
        search: Optional[str] = Field(default=None, description="Optional keyword to search subject name, slug, or abbreviation."),
        status: Optional[str] = Field(default="all", description="Filter by status ('all', 'published', or 'draft'). Default is 'all'."),
        limit: int = Field(default=30, description="Number of subjects to return (1-100, default 30)."),
        offset: int = Field(default=0, description="Starting index for pagination (default 0).")
    ) -> Dict[str, Any]:
        """List and filter academic Subjects by course, stream, year, or keyword.

        Use this to find the exact subject ID or slug before creating or listing academic resources.
        (For academic subjects & resources only — NOT blog categories.)
        """
        return await sync_to_async(resource_operations.list_subjects)(
            course=course,
            stream=stream,
            year=year,
            search=search,
            status=status,
            limit=limit,
            offset=offset,
        )

    @server.tool()
    async def list_resources(
        subject: Optional[str] = Field(default=None, description="Optional subject ID, slug, or name (e.g. 'machine-learning')."),
        course: Optional[str] = Field(default=None, description="Optional course ID, slug, or name (e.g. 'b-tech')."),
        stream: Optional[str] = Field(default=None, description="Optional stream ID, slug, or name (e.g. 'cs')."),
        year: Optional[str] = Field(default=None, description="Optional academic year ID, slug, or number (e.g. '4th-yr', '4')."),
        resource_type: Optional[str] = Field(default=None, description="Optional filter by type: 'notes', 'pyq', 'lab manual', 'video', 'image', or 'pdf'."),
        exam_type: Optional[str] = Field(default=None, description="Optional PYQ sub-category filter: 'semester' or 'sessional'."),
        educational_year: Optional[str] = Field(default=None, description="Optional educational session filter (e.g. '2025-2026')."),
        status: Optional[str] = Field(default="all", description="Filter by status ('all', 'published', or 'draft'). Default is 'all'."),
        search: Optional[str] = Field(default=None, description="Keyword to search across resource name, slug, description, content, and subject."),
        has_content: Optional[bool] = Field(default=None, description="Optional filter: True for resources with rich-text HTML content, False for resources without it."),
        sort_by: str = Field(default="updated_at", description="Sort field ('updated_at', 'created_at', 'name'). Default is 'updated_at'."),
        order: str = Field(default="desc", description="Sort direction ('desc' or 'asc'). Default is 'desc'."),
        limit: int = Field(default=20, description="Number of resources to return (1-50, default 20)."),
        offset: int = Field(default=0, description="Starting index for pagination (default 0).")
    ) -> Dict[str, Any]:
        """List, scan, and filter academic study resources (Notes, PYQs, Lab Manuals, Videos, PDFs) on GyanAangan.

        Use this for academic resources under courses/subjects — NEVER confuse with `list_blog_posts`.
        """
        try:
            return await sync_to_async(resource_operations.list_resources)(
                subject=subject,
                course=course,
                stream=stream,
                year=year,
                resource_type=resource_type,
                exam_type=exam_type,
                educational_year=educational_year,
                status=status,
                search=search,
                has_content=has_content,
                sort_by=sort_by,
                order=order,
                limit=limit,
                offset=offset,
            )
        except Exception as e:
            return {"error": f"Failed to list resources: {str(e)}"}

    @server.tool()
    async def get_resource(
        identifier: str = Field(description="The academic resource ID (e.g. '120') or slug.")
    ) -> Dict[str, Any]:
        """Retrieve full details of a specific academic resource including its rich-text HTML content, presigned PDF `file_url`, subject, and live URLs.

        (For academic resources only — use `get_blog_post` for blog posts.)
        """
        resource = await sync_to_async(resource_operations.get_resource_by_id_or_slug)(
            identifier, include_content=True
        )
        if not resource:
            return {"error": f"Resource '{identifier}' not found."}
        return resource

    @server.tool()
    async def extract_resource_pdf_text(
        identifier: str = Field(description="The academic resource ID (e.g. '120') or slug."),
        start_page: int = Field(default=1, description="1-indexed start page to extract (default 1)."),
        end_page: Optional[int] = Field(default=None, description="Optional 1-indexed end page (defaults to up to 20 pages from start_page)."),
        max_chars: int = Field(default=30000, description="Maximum characters to return (default 30000).")
    ) -> Dict[str, Any]:
        """Extract selectable text directly from an academic resource's attached PDF (`file_url` / storage) and return its presigned `file_url`.

        Use this to read PDF notes/PYQs directly from GyanAangan storage. If the PDF is scanned/image-based (`is_scanned_pdf: true`),
        use the returned `file_url` for OCR.
        """
        try:
            res = await sync_to_async(resource_operations.extract_resource_pdf_text)(
                identifier=identifier,
                start_page=start_page,
                end_page=end_page,
                max_chars=max_chars,
            )
            if not res:
                return {"error": f"Resource '{identifier}' not found."}
            return res
        except Exception as e:
            return {"error": f"Failed to extract PDF text: {str(e)}"}

    @server.tool()
    async def create_resource(
        name: str = Field(description="Title/name of the academic resource (e.g. 'Unit 1: Introduction to Machine Learning Notes')."),
        subject: str = Field(description="Target Subject ID, slug, or exact name (call `list_subjects` first to get the exact subject ID/slug)."),
        resource_type: str = Field(default="notes", description="Exact resource type: 'notes', 'pyq', 'lab manual', 'video', 'image', or 'pdf'. Default is 'notes'."),
        exam_type: Optional[str] = Field(default=None, description="Optional PYQ exam category (only when resource_type='pyq'): 'semester' or 'sessional'."),
        content: Optional[str] = Field(
            default=None,
            description=(
                "Rich-text HTML body for the resource. "
                "CRITICAL: MUST ALWAYS be clean, valid semantic HTML "
                "(e.g. <h2>, <h3>, <p>, <ul>, <ol>, <li>, <table>, <pre><code>, <blockquote>, <strong>, <em>, <a>). "
                "NEVER pass raw Markdown (#, **, -)."
            ),
        ),
        resource_link: Optional[str] = Field(default=None, description="Optional direct external URL to a PDF/document."),
        embed_link: Optional[str] = Field(default=None, description="Optional YouTube embed/watch URL (for video resources)."),
        educational_year: Optional[str] = Field(default=None, description="Optional educational session ID or name (e.g. '2025-2026'). Check `list_academic_catalog` for valid values."),
        privacy: Optional[List[str]] = Field(default=None, description="Access permissions list: ['view'] or ['view', 'download']. Defaults to ['view']."),
        status: str = Field(default="draft", description="'published' to publish live immediately, or 'draft' to save unpublished. Direct publishing is fully supported."),
        description: Optional[str] = Field(default=None, description="Short resource summary. Auto-extracted from HTML content if omitted."),
        meta_description: Optional[str] = Field(default=None, description="SEO meta description (max 160 chars)."),
        keywords: Optional[str] = Field(default=None, description="SEO keywords (comma-separated, max 200 chars)."),
        course: Optional[str] = Field(default=None, description="Optional course filter (slug/name/id) to disambiguate subject lookup."),
        stream: Optional[str] = Field(default=None, description="Optional stream filter (slug/name/id) to disambiguate subject lookup."),
        year: Optional[str] = Field(default=None, description="Optional year filter (slug/name/number) to disambiguate subject lookup."),
        uploaded_by_email: Optional[str] = Field(default=None, description="Optional contributor email/username. Defaults to DEFAULT_AUTHOR_EMAIL or primary superuser.")
    ) -> Dict[str, Any]:
        """Create a new academic study resource (Notes, PYQ, Lab Manual, Video, PDF) for a specific Subject.

        NOTE: This creates an ACADEMIC RESOURCE under a Course/Stream/Year/Subject — NOT a blog post.
        Always call `list_academic_catalog` / `list_subjects` first to select the exact subject and options.
        At least one of `content` (rich-text HTML), `resource_link`, or `embed_link` must be provided.
        Set status='published' to publish directly live (cache & Next.js ISR auto-revalidate).
        """
        args_dict = {
            "name": name, "subject": subject, "resource_type": resource_type, "exam_type": exam_type,
            "content": content, "resource_link": resource_link, "embed_link": embed_link,
            "educational_year": educational_year, "privacy": privacy, "status": status,
            "description": description, "meta_description": meta_description, "keywords": keywords,
            "course": course, "stream": stream, "year": year, "uploaded_by_email": uploaded_by_email,
        }
        try:
            res = await sync_to_async(resource_operations.create_resource)(**args_dict)
            await _audit("create_resource", "create", "resource", args_dict, result=res)
            return res
        except Exception as e:
            err = f"Failed to create resource: {str(e)}"
            await _audit("create_resource", "create", "resource", args_dict, error=err)
            return {"error": err}

    @server.tool()
    async def update_resource(
        identifier: str = Field(description="The academic resource ID or slug to update."),
        name: Optional[str] = Field(default=None, description="New resource name/title (optional)."),
        subject: Optional[str] = Field(default=None, description="Move resource to another Subject ID, slug, or name (optional)."),
        resource_type: Optional[str] = Field(default=None, description="Change resource type: 'notes', 'pyq', 'lab manual', 'video', 'image', or 'pdf' (optional)."),
        exam_type: Optional[str] = Field(default=None, description="Change PYQ exam category: 'semester', 'sessional', or '' to clear (optional, applies when resource_type='pyq')."),
        content: Optional[str] = Field(
            default=None,
            description=(
                "Replace/set the rich-text HTML content of the resource. "
                "CRITICAL: MUST ALWAYS be clean semantic HTML (<h2>, <p>, <ul>, <li>, <table>, <pre><code>, etc.). NEVER raw Markdown."
            ),
        ),
        resource_link: Optional[str] = Field(default=None, description="New external resource URL, or '' to clear (optional)."),
        embed_link: Optional[str] = Field(default=None, description="New YouTube URL, or '' to clear (optional)."),
        educational_year: Optional[str] = Field(default=None, description="New educational year ID or name, or '' to clear (optional)."),
        privacy: Optional[List[str]] = Field(default=None, description="New privacy list, e.g. ['view'] or ['view', 'download'] (optional)."),
        status: Optional[str] = Field(default=None, description="Change status to 'published' or 'draft' (optional)."),
        description: Optional[str] = Field(default=None, description="New short description (optional)."),
        meta_description: Optional[str] = Field(default=None, description="New SEO meta description, max 160 chars (optional)."),
        keywords: Optional[str] = Field(default=None, description="New SEO keywords, max 200 chars (optional)."),
        course: Optional[str] = Field(default=None, description="Optional course filter when changing subject."),
        stream: Optional[str] = Field(default=None, description="Optional stream filter when changing subject."),
        year: Optional[str] = Field(default=None, description="Optional year filter when changing subject.")
    ) -> Dict[str, Any]:
        """Update an existing academic resource — ideal for adding or editing rich-text HTML content on an existing resource,
        fixing its subject/type/privacy, or publishing it live.

        (For academic resources only — use `update_blog_post` for blog posts.)
        """
        args_dict = {
            "identifier": identifier, "name": name, "subject": subject,
            "resource_type": resource_type, "exam_type": exam_type, "content": content,
            "resource_link": resource_link, "embed_link": embed_link,
            "educational_year": educational_year, "privacy": privacy, "status": status,
            "description": description, "meta_description": meta_description, "keywords": keywords,
            "course": course, "stream": stream, "year": year,
        }
        before = await sync_to_async(resource_operations.get_resource_by_id_or_slug)(identifier, include_content=False)
        try:
            res = await sync_to_async(resource_operations.update_resource)(**args_dict)
            if not res:
                err = f"Resource '{identifier}' not found."
                await _audit("update_resource", "update", "resource", args_dict, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("update_resource", "update", "resource", args_dict, result=res, before_snapshot=before)
            return res
        except Exception as e:
            err = f"Failed to update resource: {str(e)}"
            await _audit("update_resource", "update", "resource", args_dict, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def append_to_resource_content(
        identifier: str = Field(description="The academic resource ID or slug."),
        content_to_append: str = Field(
            description=(
                "New semantic HTML section to append to the resource's rich-text content "
                "(e.g. <p>...</p>, <ul>...</ul>, <table>...</table>). NEVER raw Markdown."
            )
        ),
        heading: Optional[str] = Field(default=None, description="Optional H2 heading text for the appended section (e.g. 'Unit 2: Supervised Learning').")
    ) -> Dict[str, Any]:
        """Append a new rich-text HTML section to an existing academic resource without overwriting its existing content."""
        args_dict = {"identifier": identifier, "content_to_append": content_to_append, "heading": heading}
        before = await sync_to_async(resource_operations.get_resource_by_id_or_slug)(identifier, include_content=False)
        try:
            res = await sync_to_async(resource_operations.append_to_resource_content)(**args_dict)
            if not res:
                err = f"Resource '{identifier}' not found."
                await _audit("append_to_resource_content", "append", "resource", args_dict, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("append_to_resource_content", "append", "resource", args_dict, result=res, before_snapshot=before)
            return res
        except Exception as e:
            err = f"Failed to append to resource content: {str(e)}"
            await _audit("append_to_resource_content", "append", "resource", args_dict, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def publish_resource(
        identifier: str = Field(description="The academic resource ID or slug to publish live.")
    ) -> Dict[str, Any]:
        """Instantly publish an academic resource live on GyanAangan (auto-revalidates Redis & Next.js cache)."""
        before = await sync_to_async(resource_operations.get_resource_by_id_or_slug)(identifier, include_content=False)
        try:
            res = await sync_to_async(resource_operations.publish_resource)(identifier)
            if not res:
                err = f"Resource '{identifier}' not found."
                await _audit("publish_resource", "publish", "resource", {"identifier": identifier}, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("publish_resource", "publish", "resource", {"identifier": identifier}, result=res, before_snapshot=before)
            return res
        except Exception as e:
            err = f"Failed to publish resource: {str(e)}"
            await _audit("publish_resource", "publish", "resource", {"identifier": identifier}, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def unpublish_resource(
        identifier: str = Field(description="The academic resource ID or slug to revert to draft.")
    ) -> Dict[str, Any]:
        """Revert a published academic resource back to draft status."""
        before = await sync_to_async(resource_operations.get_resource_by_id_or_slug)(identifier, include_content=False)
        try:
            res = await sync_to_async(resource_operations.unpublish_resource)(identifier)
            if not res:
                err = f"Resource '{identifier}' not found."
                await _audit("unpublish_resource", "unpublish", "resource", {"identifier": identifier}, error=err, fallback_identifier=identifier)
                return {"error": err}
            await _audit("unpublish_resource", "unpublish", "resource", {"identifier": identifier}, result=res, before_snapshot=before)
            return res
        except Exception as e:
            err = f"Failed to unpublish resource: {str(e)}"
            await _audit("unpublish_resource", "unpublish", "resource", {"identifier": identifier}, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    @server.tool()
    async def delete_resource(
        identifier: str = Field(description="The academic resource ID or slug to delete."),
        confirm: bool = Field(default=False, description="Must be explicitly True to confirm deletion.")
    ) -> Dict[str, Any]:
        """Safely delete an academic resource from GyanAangan (requires confirm=True)."""
        if not confirm:
            return {"error": "Deletion aborted. Set 'confirm=True' to confirm deletion of this resource."}
        before = await sync_to_async(resource_operations.get_resource_by_id_or_slug)(identifier, include_content=False)
        try:
            success = await sync_to_async(resource_operations.delete_resource)(identifier)
            if not success:
                err = f"Resource '{identifier}' not found."
                await _audit("delete_resource", "delete", "resource", {"identifier": identifier, "confirm": confirm}, error=err, fallback_identifier=identifier)
                return {"error": err}
            res = {"status": "success", "message": f"Resource '{identifier}' was successfully deleted."}
            await _audit("delete_resource", "delete", "resource", {"identifier": identifier, "confirm": confirm}, result=res, before_snapshot=before, fallback_identifier=identifier)
            return res
        except Exception as e:
            err = f"Failed to delete resource: {str(e)}"
            await _audit("delete_resource", "delete", "resource", {"identifier": identifier, "confirm": confirm}, before_snapshot=before, error=err, fallback_identifier=identifier)
            return {"error": err}

    # =========================================================================
    # MCP AUDIT LOGS (Read-Only Inspection)
    # =========================================================================

    @server.tool()
    async def list_mcp_audit_logs(
        entity_type: Optional[str] = Field(default=None, description="Optional filter: 'resource', 'blog_post', or 'category'."),
        action: Optional[str] = Field(default=None, description="Optional filter: 'create', 'update', 'append', 'publish', 'unpublish', or 'delete'."),
        tool_name: Optional[str] = Field(default=None, description="Optional exact tool name filter (e.g. 'create_resource', 'update_blog_post')."),
        status: Optional[str] = Field(default=None, description="Optional filter: 'success' or 'error'."),
        days_ago: Optional[int] = Field(default=None, description="Optional lookback window in days (e.g. 7)."),
        limit: int = Field(default=25, description="Number of audit entries to return (1-100, default 25)."),
        offset: int = Field(default=0, description="Pagination offset (default 0).")
    ) -> Dict[str, Any]:
        """Inspect recent changes made through the MCP server (creates, updates, publishes, deletes) for auditing."""
        return await sync_to_async(audit.list_audit_logs)(
            entity_type=entity_type,
            action=action,
            tool_name=tool_name,
            status=status,
            days_ago=days_ago,
            limit=limit,
            offset=offset,
        )

