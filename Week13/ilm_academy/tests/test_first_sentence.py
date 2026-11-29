"""Exercise summaries in list views: whole first sentence, never cut at "e.g." or inside brackets."""
from ilm.api.service import first_sentence, list_exercises


def test_not_cut_at_eg():
    s = 'Write greet(name) that returns "hello, " followed by the name, e.g. greet("David") returns "hello, David". More.'
    assert first_sentence(s) == 'Write greet(name) that returns "hello, " followed by the name, e.g. greet("David") returns "hello, David".'


def test_long_sentence_cut_at_a_word_with_ellipsis():
    s = "Write count_digits(n) for a whole number n >= 1 that returns how many digits it has, using a while loop and // 10 (no str)."
    out = first_sentence(s, limit=120)
    assert out.endswith("…") and "(no" not in out and len(out) <= 121


def test_every_bank_summary_is_balanced():
    for q in list_exercises():
        t = q["first_line"]
        assert t.count('"') % 2 == 0 and t.count("(") <= t.count(")") and t.count("[") <= t.count("]"), t
        assert not t.rstrip("…").endswith(("e.g", "i.e")), t
