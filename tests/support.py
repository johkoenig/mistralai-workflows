# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Test support: put the pipeline tools directory on sys.path (EG-COD-11).

The pipeline tools live in .github/workflows/tools. The ".github" path component
is not a valid Python package name, so test modules cannot import the tools as
part of a package. Importing this module inserts the tools directory at the
front of sys.path; test modules then import the tools as top-level modules, the
same way the CI gates invoke them.
"""

import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
