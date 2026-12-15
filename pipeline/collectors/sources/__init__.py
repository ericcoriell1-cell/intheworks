"""Registry of collector classes by source_id."""
from .tx_open_data import TexasSalesTaxPermits, TexasTabcPending
from .tx_tabs import TexasTabs
from .ut_pmn import UtahPublicNotices

SOURCES = {cls.source_id: cls for cls in [UtahPublicNotices, TexasTabs, TexasSalesTaxPermits, TexasTabcPending]}
