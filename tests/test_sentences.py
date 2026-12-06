import random

import pytest

from app.sentences import (
    Sentence,
    Word,
    build_sentences,
    check_invariants,
    spread_collapsed,
)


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


# ---- T-W1: spread_collapsed and Sentence.words ----


def assert_words(actual, expected):
    assert [t for t, _, _ in actual] == [t for t, _, _ in expected]
    assert [x for _, a, b in actual for x in (a, b)] == pytest.approx(
        [x for _, a, b in expected for x in (a, b)]
    )


def test_spread_no_collapsed_words_unchanged():
    words = [("Hi", 0.0, 0.5), (" there", 0.5, 1.0), (" you", 1.2, 1.22)]
    assert spread_collapsed(words) == words


def test_spread_empty_list():
    assert spread_collapsed([]) == []


def test_spread_single_run_with_enough_room():
    words = [("Hi", 0.0, 1.0), (" a", 1.2, 1.2), (" bcd", 1.2, 1.2), (" end", 3.0, 4.0)]
    out = spread_collapsed(words)
    # [P.end, N.start] = [1, 3], weights 1:3 -> split at 1.5; P and N untouched
    assert out == [("Hi", 0.0, 1.0), (" a", 1.0, 1.5), (" bcd", 1.5, 3.0), (" end", 3.0, 4.0)]


def test_spread_run_pulls_in_previous_word():
    words = [("Hi", 0.0, 1.0), (" a", 1.0, 1.0), (" end", 1.05, 2.0)]
    out = spread_collapsed(words)
    # 0.05 < 0.08 -> P joins: [0, 1.05], weights Hi=2, a=1 -> 0.7 / 0.35
    assert_words(out, [("Hi", 0.0, 0.7), (" a", 0.7, 1.05), (" end", 1.05, 2.0)])
    assert out[-1] == words[-1]


def test_spread_run_pulls_in_previous_and_next_words():
    words = [("ab", 0.0, 0.1), (" c", 0.1, 0.1), (" d", 0.1, 0.1), (" ef", 0.11, 0.3)]
    out = spread_collapsed(words)
    # [0.1, 0.11] too short; with P [0, 0.11] still < 0.24; with N [0, 0.3]; weights 2,1,1,2
    assert_words(out, [("ab", 0.0, 0.1), (" c", 0.1, 0.15), (" d", 0.15, 0.2), (" ef", 0.2, 0.3)])
    assert out[-1][2] == 0.3


def test_spread_run_at_sentence_start_has_no_previous_word():
    words = [("a", 1.0, 1.0), (" b", 1.0, 1.01), (" c", 2.0, 3.0)]
    out = spread_collapsed(words)
    # lo = R[0].start = 1, hi = N.start = 2
    assert out == [("a", 1.0, 1.5), (" b", 1.5, 2.0), (" c", 2.0, 3.0)]


def test_spread_run_at_sentence_end_has_no_next_word():
    words = [("x", 0.0, 1.0), (" a", 2.0, 2.0), (" b", 2.0, 2.01)]
    out = spread_collapsed(words)
    # lo = P.end = 1, hi = R[-1].end = 2.01
    assert_words(out, [("x", 0.0, 1.0), (" a", 1.0, 1.505), (" b", 1.505, 2.01)])
    assert out[-1][2] == 2.01


def test_spread_whole_sentence_collapsed():
    words = [("a", 5.0, 5.0), (" bb", 5.0, 5.0), (" ccc", 5.01, 5.01)]
    out = spread_collapsed(words)
    # no P, no N: [5.0, 5.01], weights 1:2:3
    expected = [("a", 5.0, 5.0 + 0.01 / 6), (" bb", 5.0 + 0.01 / 6, 5.005), (" ccc", 5.005, 5.01)]
    assert_words(out, expected)
    assert out[0][1] == 5.0
    assert out[-1][2] == 5.01


def test_spread_split_is_proportional_to_alnum_count_not_length():
    # "--" and "," have no alphanumerics -> weight max(1, 0) = 1; "ab1" has 3; "é" counts as 1
    words = [
        ("p", 0.0, 1.0),
        (" --", 1.0, 1.0),
        (" ab1,", 1.0, 1.0),
        (" é", 1.0, 1.0),
        (" n", 6.0, 7.0),
    ]
    out = spread_collapsed(words)
    # [1, 6], weights 1:3:1 -> 1.0 / 2.0 / 5.0 / 6.0
    assert out[1:4] == [(" --", 1.0, 2.0), (" ab1,", 2.0, 5.0), (" é", 5.0, 6.0)]


def test_spread_pulled_in_words_keep_new_times_for_later_runs():
    words = [
        ("aa", 0.0, 0.1),
        (" b", 0.1, 0.1),
        (" cc", 0.11, 0.2),
        (" d", 0.2, 0.2),
        (" zz", 0.21, 0.5),
    ]
    out = spread_collapsed(words)
    # run1 [b]: [0.1, 0.11] too short -> P: [0, 0.11] still short -> N: [0, 0.2], weights 2,1,2
    #   -> aa 0-0.08, b 0.08-0.12, cc 0.12-0.2
    # run2 [d]: P = cc with its NEW times (0.12, 0.2); [0.2, 0.21] too short -> lo = 0.12
    #   (not cc's original start 0.11), pull zz in (hi = 0.5), weights 2,1,2 over [0.12, 0.5]
    expected = [
        ("aa", 0.0, 0.08),
        (" b", 0.08, 0.12),
        (" cc", 0.12, 0.272),
        (" d", 0.272, 0.348),
        (" zz", 0.348, 0.5),
    ]
    assert_words(out, expected)


@pytest.mark.parametrize("seed", range(20))
def test_spread_output_is_contiguous_non_decreasing_and_keeps_text(seed):
    rng = random.Random(seed)
    words = []
    t = 0.0
    for i in range(rng.randint(1, 30)):
        start = t + rng.choice([0.0, 0.0, 0.05, 0.3])
        end = start + rng.choice([0.0, 0.0, 0.01, 0.05, 0.4])
        words.append((rng.choice(["a", " bb", " ccc,", " --", " dddd"]) + str(i), start, end))
        t = end
    out = spread_collapsed(words)
    assert len(out) == len(words)
    assert [x[0] for x in out] == [x[0] for x in words]
    prev_end = -1.0
    for _, a, b in out:
        assert a <= b
        assert a >= prev_end - 1e-9  # inputs are non-overlapping, so the output must stay so
        prev_end = b


def test_spread_reversed_timestamps_never_interpolate_backwards():
    words = [("a", 5.0, 4.0), (" bb", 4.0, 3.0), (" ccc", 3.0, 2.0)]  # every word end < start
    out = spread_collapsed(words)
    assert [x[0] for x in out] == [x[0] for x in words]
    prev_start = float("-inf")
    for _, a, b in out:
        assert a <= b
        assert a >= prev_start
        prev_start = a


def test_spread_whole_sentence_collapsed_is_contiguous():
    words = [(f" w{i}", 2.0, 2.0) for i in range(7)]
    words[-1] = (" w6", 2.0, 2.015)
    out = spread_collapsed(words)
    assert out[0][1] == 2.0
    assert out[-1][2] == 2.015
    for (_, _, e1), (_, s2, _) in zip(out, out[1:], strict=False):
        assert e1 == s2
    assert all(b >= a for _, a, b in out)


def test_build_sentences_words_concatenate_to_text_and_keep_ranges():
    words = [
        w("Hello", 1.0, 1.5),
        w(" big", 1.5, 1.5),
        w(" world.", 1.5, 1.5, "."),
        w(" Next", 3.0, 3.4),
        w(" one?", 3.4, 3.9, "?"),
    ]
    sentences = build(words, duration=10.0)
    assert len(sentences) == 2
    first, second = sentences
    assert len(first.words) == 3 and len(second.words) == 2
    for sent, n in ((first, 3), (second, 2)):
        assert isinstance(sent.words, tuple) and all(isinstance(x, tuple) for x in sent.words)
        assert len(sent.words) == n
    assert "".join(t for t, _, _ in first.words).strip() == first.text == "Hello big world."
    assert "".join(t for t, _, _ in second.words).strip() == second.text == "Next one?"
    # sentence ranges still use the original (collapsed) timings
    assert (first.start, first.end, first.clip_start, first.clip_end) == (1.0, 1.5, 0.5, 1.7)
    assert (second.start, second.end, second.clip_start, second.clip_end) == (3.0, 3.9, 2.5, 4.1)
    # collapsed words were spread: "big"/"world." share [1.5, 1.5] -> pulled P "Hello" in
    assert first.words[0][1] == 1.0 and first.words[-1][2] == 1.5
    assert first.words[1][2] - first.words[1][1] > 0
    assert second.words == ((" Next", 3.0, 3.4), (" one?", 3.4, 3.9))


def test_sentence_words_defaults_to_empty_tuple():
    assert Sentence(0, 1.0, 2.0, 0.5, 2.2, "x").words == ()
