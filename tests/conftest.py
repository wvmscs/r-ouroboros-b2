# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
import pathlib
import sys

# The skill is imported as the package `b2_bridge`, as Ouroboros loads it.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "skill"))
