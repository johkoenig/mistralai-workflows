# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""The worker entrypoint discovers every workflow of every area in ``worker.workflows``."""

from __future__ import annotations

import pytest
from mistralai import workflows

pytestmark = pytest.mark.integration


ALL_WORKFLOW_NAMES = {
    "http-request",
    "odf-text-to-pdf",
    "pdf-duplex-merge",
    "pdf-compress",
    "pdf-merge",
    "pdf-ocr",
    "pdf-resize",
    "pdf-rotate",
    "pdf-scanner-processor",
    "pdf-split",
    "pdf-vision",
}


def test_worker_workflows_package_discovers_all_areas() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows")
    names = {workflows.get_workflow_definition(c).name for c in classes}
    assert ALL_WORKFLOW_NAMES <= names
