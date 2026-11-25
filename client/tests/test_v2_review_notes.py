"""Internal receipt identity stays distinct from the user's consent note."""

import pytest
from parsetrail.gui.v2_review_notes import user_review_note


@pytest.mark.parametrize("label", ["Ordinary review", "Review", "Resolution", "Occurrence"])
def test_exact_trailing_internal_identity_does_not_change_the_authored_note(label):
    assert user_review_note("Reviewed card charge\n[" + label + " set " + "a" * 64 + "]") == "Reviewed card charge"


@pytest.mark.parametrize(
    "reason",
    [
        "My [Ordinary review set short] note",
        "User note\n[Ordinary review set short]",
        "[Ordinary review set " + "a" * 64 + "]\nUser note",
    ],
)
def test_user_content_and_nontrailing_or_invalid_markers_are_preserved(reason):
    assert user_review_note(reason) == reason
