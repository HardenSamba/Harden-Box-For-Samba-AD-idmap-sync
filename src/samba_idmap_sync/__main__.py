"""Running the package with python3 -m samba_idmap_sync, as the service does for its children."""

from __future__ import annotations

import sys

from samba_idmap_sync.cli import main

sys.exit(main())
