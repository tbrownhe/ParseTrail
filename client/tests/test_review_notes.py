import pytest
from parsetrail.gui.review_notes import user_review_note


@pytest.mark.parametrize("kind", ["set", "change"])
def test_resolution_authorization_tail_is_display_only_metadata(kind):
    raw = "Owner's reviewed note\n[Selected authorization " + "a" * 64 + "]\n[Resolution " + kind + " " + "b" * 64 + "]"
    assert user_review_note(raw) == "Owner's reviewed note"
    assert raw.endswith("b" * 64 + "]")


@pytest.mark.parametrize("prefix", ["Ordinary review", "Review", "Resolution", "Occurrence"])
def test_existing_set_notes_remain_supported(prefix):
    assert user_review_note("Reviewed\n[" + prefix + " set " + "a" * 64 + "]") == "Reviewed"


@pytest.mark.parametrize(
    "text",
    [
        "User prose [Selected authorization abc]",
        "Reviewed\n[Selected authorization " + "a" * 64 + "]",
        "Reviewed\n[Selected authorization " + "a" * 64 + "]\n[Resolution change " + "b" * 63 + "]",
        "Reviewed\n[Selected authorization " + "a" * 64 + "]\n[Resolution change " + "b" * 64 + "]\nUser suffix",
    ],
)
def test_inexact_or_unanchored_user_text_is_preserved(text):
    assert user_review_note(text) == text
