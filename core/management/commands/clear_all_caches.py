from django.core.management.base import BaseCommand
from core.cache_control import (
    clear_redis_cache,
    normalize_paths_input,
    purge_cloudflare_everything,
    revalidate_all_nextjs_sync,
    revalidate_nextjs_paths_sync,
)


class Command(BaseCommand):
    help = "Flush Redis cache, revalidate Next.js ISR cache (full site or paths), and/or purge Cloudflare edge cache."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Flush Redis, revalidate ENTIRE Next.js cache, and purge Cloudflare.")
        parser.add_argument("--redis", nargs="?", const="all", help="Clear Redis ('all' or a specific prefix like 'resources').")
        parser.add_argument("--nextjs-all", action="store_true", help="Revalidate ENTIRE Next.js ISR cache (path='/', type='layout').")
        parser.add_argument("--cloudflare", action="store_true", help="Purge all Cloudflare edge cache.")
        parser.add_argument("--paths", nargs="+", help="Specific Next.js paths/URLs to revalidate.")

    def handle(self, *args, **options):
        did_something = False

        if options["all"] or options["redis"]:
            prefix = "all" if options["all"] else options["redis"]
            msg = clear_redis_cache(prefix)
            self.stdout.write(self.style.SUCCESS(f"[Redis] {msg}"))
            did_something = True

        if options["all"] or options["nextjs_all"]:
            ok, msg = revalidate_all_nextjs_sync()
            style = self.style.SUCCESS if ok else self.style.ERROR
            self.stdout.write(style(f"[Next.js] {msg}"))
            did_something = True
        elif options["paths"]:
            paths = normalize_paths_input("\n".join(options["paths"]))
            ok, msg = revalidate_nextjs_paths_sync(paths)
            style = self.style.SUCCESS if ok else self.style.ERROR
            self.stdout.write(style(f"[Next.js] {msg}"))
            did_something = True

        if options["all"] or options["cloudflare"]:
            ok, msg = purge_cloudflare_everything()
            style = self.style.SUCCESS if ok else self.style.WARNING
            self.stdout.write(style(f"[Cloudflare] {msg}"))
            did_something = True

        if not did_something:
            self.stdout.write("Specify --all, --redis [prefix], --nextjs-all, --cloudflare, or --paths /path1 /path2")
