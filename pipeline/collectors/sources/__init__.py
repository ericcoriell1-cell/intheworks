"""Registry of collector classes by source_id."""
from .ut_pmn import UtahPublicNotices

SOURCES = {cls.source_id: cls for cls in [UtahPublicNotices]}
