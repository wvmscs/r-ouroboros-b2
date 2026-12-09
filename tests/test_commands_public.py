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


def test_the_reply_tool_says_what_stays_private():
    text = commands.reply_tool_description()
    assert "posted for you" in text and "posted twice" in text
    assert "BIBLE.md" in text and "Never speak of how you work inside" in text


def test_the_reply_tool_asks_for_the_language_of_the_message():
    assert "language of the message you answer" in commands.reply_tool_description()
