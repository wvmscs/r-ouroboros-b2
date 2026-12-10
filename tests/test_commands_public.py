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


def test_a_name_close_to_a_known_group_is_found():
    names = ["#general", "Famille#general", "Famille", "geo:ejb2b2", "geo:u0"]
    assert commands.near_names("geo:uo", names) == ["geo:u0"]
    assert commands.near_names("#geo:uo", names) == ["geo:u0"]
    assert commands.near_names("GEO:U0", names) == []  # the same name: not a slip
    assert commands.near_names("#genral", names) == ["#general"]
    assert commands.near_names("Famile#general", names) == ["Famille#general"]
    assert commands.near_names("#genearl", names) == ["#general"]
    assert commands.near_names("#club", names) == []


def test_a_location_with_a_letter_no_geohash_has_is_told():
    assert commands.bad_geohash("#geo:uo") and commands.bad_geohash("geo:") and commands.bad_geohash("geo:al")
    assert not commands.bad_geohash("geo:u0") and not commands.bad_geohash("#club")
    words = commands.texts("fr")
    assert "a, i, l ni o" in commands.unknown_group(words, "order_unknown", "geo:uoa", [])


def test_the_answer_gives_the_command_to_send_again():
    words = commands.texts("fr")
    answer = commands.unknown_group(words, "order_unknown", "geo:uo", ["geo:u0"], "retry_order", order="Reste silencieux.")
    assert "Vouliez-vous dire geo:u0 ?" in answer and answer.endswith("/groupe geo:u0 Reste silencieux.")
    answer = commands.unknown_group(words, "order_unknown", "#x", ["#a", "#b"])
    assert "#a, #b" in answer
    assert commands.unknown_group(words, "order_unknown", "#x", []) == commands.say(words, "order_unknown", name="#x")
