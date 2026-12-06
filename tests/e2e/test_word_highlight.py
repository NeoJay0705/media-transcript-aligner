"""T-W3: word highlight on the player page, measured in headless Chromium (synthetic audio)."""

import pytest

from app.sentences import Sentence
from tests.e2e.helpers import PLAYER_VIDEO_ID, seed_video
from tests.e2e.test_player import (
    LOG_JS,
    PAUSED,
    PLAYING,
    click_row,
    events,
    press_pause,
    set_mode,
    toggle,
    wait_events,
)

pytestmark = pytest.mark.e2e

DELAY = 0.4  # HIGHLIGHT_DELAY_SECONDS in player.js
TOL = 0.1
VIEWPORT = {"width": 900, "height": 600}


def make_sentences(duration: float) -> list[Sentence]:
    """Explicit word times (absolute seconds). Highlight is delayed by 0.4 s:
    0: "one two three four", a 0.8 s gap between "two" and "three" (lit ct 1.4-2.2 is dark);
       the last word "four" [2.2, 2.9] is lit while currentTime is in [2.6, 3.3]
    1: starts 0.1 s after 0 ends; clip_start 2.8 -> t = 2.4 lies in "four" (sentence 0)
    2: no words (plain text)
    3: last sentence, plays to the end of the audio; its only word ends at the audio end
    """
    return [
        Sentence(
            0, 0.2, 2.9, 0.1, 3.4, "one two three four",
            (
                (" one", 0.2, 0.6), (" two", 0.6, 1.0),
                (" three", 1.8, 2.2), (" four", 2.2, 2.9),
            ),
        ),
        Sentence(
            1, 3.0, 3.8, 2.8, 4.0, "five, six.",
            ((" five,", 3.0, 3.4), (" six.", 3.4, 3.8)),
        ),
        Sentence(2, 5.0, 6.0, 4.8, 6.2, "Plain sentence here."),
        Sentence(3, 11.0, duration, 10.8, duration, "the end", ((" the end", 11.0, duration),)),
    ]  # fmt: skip


GAP = (1.0, 1.8)  # no word in sentence 0 between these word times


@pytest.fixture
def wp(data_dir, audio_fixture, start_server, new_page):
    audio, duration = audio_fixture
    sentences = make_sentences(duration)
    seed_video(
        data_dir, PLAYER_VIDEO_ID, title="Words", duration=duration,
        sentences=sentences, audio=audio, with_words=True,
    )  # fmt: skip
    server = start_server()
    page = new_page(VIEWPORT)
    page.goto(f"{server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    page.wait_for_function("document.querySelector('audio').readyState >= 1")
    page.evaluate(LOG_JS)
    page.sentences = sentences
    return page


# every class change anywhere in the list -> snapshot of what is lit (precise, not sampled)
WATCH_JS = """() => {
  const list = document.getElementById('sentence-list');
  const a = document.querySelector('audio');
  window.__snaps = [];
  new MutationObserver(() => {
    const lit = [...list.querySelectorAll('.word-now')].map((w) => {
      const row = w.closest('.row');
      return [Number(row.dataset.idx), [...row.querySelectorAll('.w')].indexOf(w)];
    });
    window.__snaps.push({ ct: a.currentTime, cur: Number(list.dataset.current), lit });
  }).observe(list, { subtree: true, attributes: true, attributeFilter: ['class'] });
}"""

# sample every 50 ms for `ms`; resolves with [{ct, n, lit: [[row, wordIdx]...]}]
SAMPLE_JS = """(ms) => new Promise((resolve) => {
  const list = document.getElementById('sentence-list');
  const a = document.querySelector('audio');
  const out = [];
  const t0 = performance.now();
  const id = setInterval(() => {
    const lit = [...list.querySelectorAll('.word-now')].map((w) => {
      const row = w.closest('.row');
      return [Number(row.dataset.idx), [...row.querySelectorAll('.w')].indexOf(w)];
    });
    out.push({ ct: a.currentTime, n: lit.length, lit, paused: a.paused });
    if (performance.now() - t0 >= ms) { clearInterval(id); resolve(out); }
  }, 50);
})"""


def start_sampling(page, ms):
    """Begin sampling; returns a function that waits for and returns the samples."""
    # the arrow body has no `return`, so evaluate does not wait for the promise
    page.evaluate(f"() => {{ window.__samples = ({SAMPLE_JS})({ms}); }}")
    return lambda: page.evaluate("window.__samples")


def lit_now(page):
    return page.evaluate("document.querySelectorAll('.word-now').length")


def wait_lit(page, timeout=10000):
    page.wait_for_function("document.querySelectorAll('.word-now').length > 0", timeout=timeout)


# a. rendering
def test_rendering_spans_and_text(wp):
    for s in wp.sentences:
        row = f'.row[data-idx="{s.idx}"]'
        assert wp.locator(f"{row} .text .w").count() == len(s.words)
        assert wp.evaluate(f"document.querySelector('{row} .text').textContent") == s.text
    # span text has no whitespace; whitespace sits between spans as plain text nodes
    info = wp.evaluate(
        """() => {
          const t = document.querySelector('.row[data-idx="0"] .text');
          return {
            spans: [...t.querySelectorAll('.w')].map((w) => w.textContent),
            first: t.firstChild.nodeName,
            last: t.lastChild.nodeName,
            texts: [...t.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent),
          };
        }"""
    )
    assert info["spans"] == ["one", "two", "three", "four"]
    assert info["first"] == "SPAN" and info["last"] == "SPAN"
    assert info["texts"] == [" ", " ", " "]
    assert wp.evaluate("document.querySelector('.row[data-idx=\"1\"] .text').textContent") == (
        "five, six."
    )


def test_sentence_without_words_is_plain_text(wp):
    row = '.row[data-idx="2"] .text'
    assert wp.locator(f"{row} .w").count() == 0
    assert wp.evaluate(f"document.querySelector('{row}').children.length") == 0
    assert wp.text_content(row) == "Plain sentence here."


# b. single mode: at most one lit word, at the delayed time, dark in the gap
def test_single_mode_lights_the_word_at_delayed_time(wp):
    words = wp.sentences[0].words
    get = start_sampling(wp, 2600)
    click_row(wp, 0)
    samples = get()
    assert len(samples) >= 40
    lit_samples = 0
    gap_samples = 0
    for smp in samples:
        assert smp["n"] <= 1, smp
        ct = smp["ct"]
        if smp["n"] == 1:
            lit_samples += 1
            row, k = smp["lit"][0]
            assert row == 0
            _, start, end = words[k]
            assert start + DELAY - TOL <= ct <= end + DELAY + TOL, (smp, words[k])
        if not smp["paused"] and GAP[0] + DELAY + TOL <= ct <= GAP[1] + DELAY - TOL:
            gap_samples += 1
            assert smp["n"] == 0, smp
    assert lit_samples >= 10
    assert gap_samples >= 5  # the gap window (ct 1.5-2.1) was really sampled


# c. pause clears the highlight
def test_pause_clears_highlight(wp):
    click_row(wp, 0)
    wait_lit(wp)
    press_pause(wp)
    assert lit_now(wp) == 0
    wp.wait_for_timeout(300)  # a late frame/timeupdate must not light it again
    assert lit_now(wp) == 0


def test_repeat_wait_and_clip_end_have_no_highlight(wp):
    set_mode(wp, "repeat")
    wp.evaluate(WATCH_JS)
    click_row(wp, 0)
    wait_events(wp, "pause", 1)  # clip_end reached: the 0.5 s repeat wait begins
    assert toggle(wp) == PLAYING
    assert lit_now(wp) == 0
    assert any(s["lit"] for s in wp.evaluate("window.__snaps"))  # it had been lit before
    press_pause(wp)
    assert lit_now(wp) == 0


def test_play_to_the_end_clears_highlight(wp):
    wp.evaluate(WATCH_JS)
    click_row(wp, 3)  # its word is lit while currentTime is 11.4 .. audio end
    wait_events(wp, "pause", 1)
    wp.wait_for_function("document.querySelector('audio').paused")
    assert any(s["lit"] for s in wp.evaluate("window.__snaps"))
    assert lit_now(wp) == 0
    assert toggle(wp) == PAUSED


def test_click_other_sentence_clears_stale_word(wp):
    click_row(wp, 0)
    wait_lit(wp)
    click_row(wp, 2)  # no words: nothing may stay lit from sentence 0
    assert wp.evaluate("document.querySelectorAll('.row[data-idx=\"0\"] .word-now').length") == 0
    wp.wait_for_timeout(300)
    assert lit_now(wp) == 0


# d. repeat and continuous light words too
@pytest.mark.parametrize("mode", ["repeat", "continuous"])
def test_repeat_and_continuous_modes_light_words(wp, mode):
    set_mode(wp, mode)
    get = start_sampling(wp, 2000)
    click_row(wp, 0)
    samples = get()
    assert any(smp["n"] == 1 for smp in samples)
    assert all(smp["n"] <= 1 for smp in samples)
    if toggle(wp) == PLAYING:
        press_pause(wp)


# e. single mode must not light the previous sentence; continuous (control) does
def test_single_mode_does_not_light_previous_sentence(wp):
    wp.evaluate(WATCH_JS)
    s1 = wp.sentences[1]
    click_row(wp, 1)
    wp.wait_for_function(
        "document.querySelector('audio').currentTime >= %f" % (s1.clip_start + 0.6)
    )
    press_pause(wp)
    snaps = wp.evaluate("window.__snaps")
    # no row-0 word ever lit (t = clip_start - 0.4 = 2.4 is inside "four" of sentence 0)
    assert all(row != 0 for smp in snaps for row, _ in smp["lit"]), snaps
    last_word = wp.sentences[0].words[-1]
    assert last_word[1] <= s1.clip_start - DELAY < last_word[2]  # the seed is set up as intended


def test_continuous_mode_click_does_not_light_previous_sentence(wp):
    # same click/seed as the single-mode test: t = clip_start - 0.4 = 2.4 is inside "four" of
    # sentence 0, whose audio was never played in this run -> nothing in row 0 may light
    set_mode(wp, "continuous")
    wp.evaluate(WATCH_JS)
    s1 = wp.sentences[1]
    click_row(wp, 1)
    wp.wait_for_function(
        "document.querySelector('audio').currentTime >= %f" % (s1.clip_start + 0.6)
    )
    press_pause(wp)
    snaps = wp.evaluate("window.__snaps")
    assert all(row != 0 for smp in snaps for row, _ in smp["lit"]), snaps
    last_word = wp.sentences[0].words[-1]
    assert last_word[1] <= s1.clip_start - DELAY < last_word[2]  # the seed is set up as intended


def test_continuous_resume_does_not_relight_word_that_ended_before_pause(wp):
    # "four" [2.2, 2.9] is lit while currentTime is 2.6-3.3. Pause at ~3.05 (it was lit), resume:
    # it must not be lit again (its audio ended before the resume position).
    set_mode(wp, "continuous")
    wp.evaluate(WATCH_JS)
    click_row(wp, 0)
    wp.wait_for_function("document.querySelector('audio').currentTime >= 3.05", timeout=15000)
    press_pause(wp)
    paused_at = wp.evaluate("document.querySelector('audio').currentTime")
    assert paused_at < 3.25, paused_at  # still inside the window where "four" would re-light
    assert any(row == 0 and k == 3 for s in wp.evaluate("window.__snaps") for row, k in s["lit"])
    wp.evaluate("window.__snaps = []")
    wp.click("#btn-play")
    assert toggle(wp) == PLAYING
    wp.wait_for_function(
        "document.querySelector('audio').currentTime >= %f" % (paused_at + 0.3), timeout=15000
    )
    press_pause(wp)
    snaps = wp.evaluate("window.__snaps")
    assert all(row != 0 for smp in snaps for row, _ in smp["lit"]), snaps


# f. continuous: previous row's last word lights up after the row switch
def test_continuous_previous_last_word_lit_across_boundary(wp):
    set_mode(wp, "continuous")
    wp.evaluate(WATCH_JS)
    click_row(wp, 0)
    wp.wait_for_function("document.querySelector('audio').currentTime >= 3.5", timeout=15000)
    press_pause(wp)
    snaps = wp.evaluate("window.__snaps")
    crossed = [s for s in snaps if s["cur"] == 1 and s["lit"] == [[0, 3]]]
    assert crossed, snaps
    assert all(len(s["lit"]) <= 1 for s in snaps)
    for s in crossed:  # "four" [2.2, 2.9] -> lit while currentTime is 2.6-3.3
        assert 2.6 - TOL <= s["ct"] <= 3.3 + TOL, s


# g. clicking a word starts playback at the sentence's clip_start
@pytest.mark.parametrize("i,k", [(0, 0), (0, 3), (1, 1)])
def test_click_word_starts_at_clip_start(wp, i, k):
    wp.locator(f'.row[data-idx="{i}"] .w').nth(k).click()
    wait_events(wp, "playing", 1)
    first = events(wp, "playing")[0]
    assert abs(first["ct"] - wp.sentences[i].clip_start) < 0.1, first
    assert wp.get_attribute("#sentence-list", "data-current") == str(i)
    assert toggle(wp) == PLAYING
    press_pause(wp)
