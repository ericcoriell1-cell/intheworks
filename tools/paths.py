"""Public URL path for each location's free site.

A location's data keeps its original slug (content/<slug>/, /data/<slug>/..., /api/calendar/<slug>.ics,
the app and calendar subscriptions use it), while its pages can live under a nicer path.
The Utah market moved from /lehi/ to /north-utah-county/ on 2026-12-17; src/worker.js 301s every
old /lehi/... URL to the same page under the new path, so links in sent issues keep working.
"""

SITE_PATH = {"lehi": "north-utah-county"}


def site_path(slug):
    return SITE_PATH.get(slug, slug)
