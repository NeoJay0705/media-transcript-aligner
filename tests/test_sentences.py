import pytest

from app.sentences import Sentence, Word, build_sentences, check_invariants


def w(text, start, end, label=""):
    return Word(text=text, start=start, end=end, label=label)


def build(words, duration=100.0):
    return build_sentences(words, duration)


def test_empty_list():
    assert build([]) == []


def test_split_on_period_and_question():
    words = [
        w("Hello", 1.0, 1.5),
        w(" world.", 1.5, 2.0, "."),
        w(" Is", 3.0, 3.3),
        w(" it?", 3.3, 4.0, "?"),
        w(" Yes", 5.0, 5.5, "."),
    ]
    s = build(words)
    assert [x.text for x in s] == ["Hello world.", "Is it?", "Yes"]
    assert [x.idx for x in s] == [0, 1, 2]


def test_no_split_on_comma_colon_or_text_suffix():
    words = [
        w("a,", 1.0, 1.5, ","),
        w(" b:", 1.5, 2.0, ":"),
        w(" c.", 2.0, 2.5, ""),  # text ends with "." but label is empty
        w(" d", 2.5, 3.0),
    ]
    s = build(words)
    assert len(s) == 1
    assert s[0].text == "a, b: c. d"


def test_no_final_punctuation_last_words_form_sentence():
    words = [w("One.", 1.0, 1.5, "."), w(" two", 2.0, 2.5), w(" three", 2.5, 3.0)]
    s = build(words)
    assert [x.text for x in s] == ["One.", "two three"]
    assert (s[1].start, s[1].end) == (2.0, 3.0)


def test_first_sentence_clip_start_floor_at_zero():
    s = build([w("Hi.", 0.2, 1.0, ".")])
    assert s[0].clip_start == 0.0


def test_first_sentence_start_at_least_half_second():
    s = build([w("Hi.", 2.0, 3.0, ".")])
    assert s[0].clip_start == 1.5
    s = build([w("Hi.", 0.5, 1.0, ".")])
    assert s[0].clip_start == 0.0


def two(gap, a=(1.0, 2.0), dur=100.0):
    b_start = a[1] + gap
    return build([w("A.", a[0], a[1], "."), w(" B.", b_start, b_start + 1.0, ".")], dur)


def test_gap_less_than_half_second():
    s = two(0.3)
    assert s[1].clip_start == s[0].end == 2.0


def test_gap_exactly_zero():
    s = two(0.0)
    assert s[1].clip_start == 2.0
    assert s[0].clip_end == 2.0
    assert s[0].clip_end == s[1].start


def test_gap_at_least_half_second():
    s = two(0.5)
    assert s[1].clip_start == pytest.approx(2.0)  # == prev end == start - 0.5
    s = two(0.9)
    assert s[1].clip_start == pytest.approx(s[1].start - 0.5)
    assert s[1].clip_start > s[0].end


def test_clip_end_limited_by_next_start_and_plus_point_two():
    s = two(0.1)
    assert s[0].clip_end == pytest.approx(2.1)  # next start
    s = two(0.7)
    assert s[0].clip_end == pytest.approx(2.2)  # end + 0.2


def test_last_sentence_clip_end_limited_by_duration():
    s = build([w("A.", 1.0, 2.0, ".")], duration=2.1)
    assert s[0].clip_end == 2.1
    s = build([w("A.", 1.0, 2.0, ".")], duration=10.0)
    assert s[0].clip_end == pytest.approx(2.2)
    s = build([w("A.", 1.0, 2.0, ".")], duration=2.0)
    assert s[0].clip_end == 2.0


def test_zero_duration_sentence_merged_into_next():
    words = [
        w("A.", 1.0, 2.0, "."),
        w(" Uh.", 3.0, 3.0, "."),
        w(" B.", 3.0, 4.0, "."),
    ]
    s = build(words)
    assert [x.text for x in s] == ["A.", "Uh. B."]
    assert (s[1].start, s[1].end) == (3.0, 4.0)


def test_two_consecutive_zero_duration_sentences_merged():
    words = [
        w("A.", 1.0, 2.0, "."),
        w(" X.", 3.0, 3.0, "."),
        w(" Y.", 3.0, 3.0, "."),
        w(" B.", 3.0, 4.0, "."),
    ]
    s = build(words)
    assert [x.text for x in s] == ["A.", "X. Y. B."]
    assert [x.idx for x in s] == [0, 1]


def test_consecutive_short_sentences_summing_over_threshold():
    words = [
        w("A.", 1.0, 1.06, "."),
        w(" B.", 1.06, 1.12, "."),
        w(" C.", 2.0, 3.0, "."),
    ]
    s = build(words)
    assert [x.text for x in s] == ["A. B.", "C."]


def test_zero_duration_last_sentence_merged_into_previous():
    words = [
        w("A.", 1.0, 2.0, "."),
        w(" B.", 3.0, 4.0, "."),
        w(" Um.", 5.0, 5.0, "."),
    ]
    s = build(words)
    assert [x.text for x in s] == ["A.", "B. Um."]
    assert (s[1].start, s[1].end) == (3.0, 5.0)


def test_single_short_sentence_kept():
    s = build([w("Hm.", 1.0, 1.0, ".")])
    assert len(s) == 1
    assert s[0].text == "Hm."
    check_invariants(s, 100.0)


def test_all_short_collapse_to_one():
    words = [w("A.", 1.0, 1.0, "."), w(" B.", 1.0, 1.0, "."), w(" C.", 1.0, 1.0, ".")]
    s = build(words)
    assert len(s) == 1
    assert s[0].text == "A. B. C."


def test_text_concatenation_and_stripping():
    words = [w("  Hello", 1.0, 1.5), w(" there", 1.5, 2.0), w(" friend.  ", 2.0, 3.0, ".")]
    s = build(words)
    assert s[0].text == "Hello there friend."


def test_overlapping_word_times_still_satisfy_invariants():
    words = [
        w("A.", 1.0, 3.0, "."),
        w(" B.", 2.5, 4.0, "."),  # starts before A ends
        w(" C.", 3.9, 5.0, "."),
    ]
    s = build(words, duration=5.0)
    check_invariants(s, 5.0)
    for x in s:
        assert x.clip_start <= x.start
        assert x.clip_end >= x.end


def test_check_invariants_passes_on_built_results():
    words = [
        w("A.", 0.0, 1.0, "."),
        w(" B?", 1.0, 2.0, "?"),
        w(" C", 4.0, 5.0),
    ]
    check_invariants(build(words, 5.0), 5.0)
    check_invariants([], 5.0)


def S(idx=0, start=1.0, end=2.0, cs=0.5, ce=2.2):
    return Sentence(idx=idx, start=start, end=end, clip_start=cs, clip_end=ce, text="x")


@pytest.mark.parametrize(
    "bad",
    [
        [S(cs=-0.1)],  # negative clip_start
        [S(cs=2.2, ce=2.2)],  # clip_start == clip_end
        [S(cs=3.0, ce=2.2)],  # clip_start > clip_end
        [S(ce=10.5)],  # clip_end beyond duration
        [S(idx=1)],  # idx != position
        [S(idx=0), S(idx=1, start=1.0)],  # start not strictly increasing
        [S(idx=0), S(idx=1, start=0.5)],  # start decreasing
    ],
)
def test_check_invariants_raises_on_bad_list(bad):
    with pytest.raises(ValueError):
        check_invariants(bad, 10.0)


def test_last_word_end_beyond_duration_is_clamped():
    sentences = build([w("Hi.", 1.0, 5.2, ".")], duration=5.0)
    assert sentences[-1].clip_end == 5.0
    check_invariants(sentences, 5.0)


def test_last_word_end_beyond_duration_multiple_sentences():
    sentences = build([w("A.", 1.0, 2.0, "."), w(" B.", 3.0, 5.001, ".")], duration=5.0)
    assert [s.clip_end for s in sentences][-1] == 5.0
    check_invariants(sentences, 5.0)
