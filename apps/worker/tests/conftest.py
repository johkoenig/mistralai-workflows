# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

import os

# The worker reads FILE_CONNECTORS_NEXTCLOUD_MCP at import time (no default since
# #196); the suite mounts one file connector slot under the historic test name.
os.environ.setdefault("FILE_CONNECTORS_NEXTCLOUD_MCP", "nextcloud")

pytest_plugins = ("mistralai.workflows.testing.fixtures",)
