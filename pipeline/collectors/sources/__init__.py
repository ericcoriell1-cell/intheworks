"""Registry of collector classes by source_id."""
from .inbox import InboxImport
from .tx_open_data import TexasSalesTaxPermits, TexasTabcPending
from .tx_tabs import TexasTabs
from .ut_events import (AmericanForkEvents, EagleMountainEvents, SaratogaEvents, ThanksgivingPointEvents,
                        VineyardEvents)
from .ut_pmn import UtahPublicNotices
from .ut_saratoga_rap import SaratogaRapSheet

SOURCES = {cls.source_id: cls for cls in [UtahPublicNotices, InboxImport, TexasTabs, TexasSalesTaxPermits, TexasTabcPending,
                                   SaratogaEvents, AmericanForkEvents, EagleMountainEvents, VineyardEvents,
                                   ThanksgivingPointEvents, SaratogaRapSheet]}
