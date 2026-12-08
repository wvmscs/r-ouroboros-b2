# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The public mark of an owner's group order, as models write it."""

from b2_bridge.lib import commands


def test_the_public_mark_is_found_in_markdown():
    assert commands.public("[public] Bonjour") == "Bonjour"
    assert commands.public("[PUBLIC]: Bonjour") == "Bonjour"
    assert commands.public("**[public] Bonjour à tous !**\n\nJe suis là.") == "**Bonjour à tous !**\n\nJe suis là."
    assert commands.public("**[public]** Bonjour") == "Bonjour"
    assert commands.public("> [public] Bonjour") == "Bonjour"
    assert commands.public("Voici [public] Bonjour") is None
    assert commands.public("Résumé privé") is None
