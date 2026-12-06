"""T-E1 (player): playback rules measured in headless Chromium against a real server."""

import time

import pytest

from tests.e2e.helpers import PLAYER_VIDEO_ID, player_sentences, seed_video

pytestmark = pytest.mark.e2e

VIEWPORT = {"width": 900, "height": 320}  # small: not all rows fit at once

LOG_JS = """() => {
  const a = document.querySelector('audio');
  window.__log = [];
  for (const ev of ['play', 'playing', 'pause', 'seeked', 'ended']) {
    a.addEventListener(ev, () => {
      // the app's own listener runs first, so the toggle already reflects this event
      const b = document.getElementById('btn-play');
      window.__log.push({
        ev, t: performance.now(), ct: a.currentTime,
        state: b.dataset.state, label: b.textContent,
      });
    });
  }
}"""

CURRENT_JS = """() => {
  const list = document.getElementById('sentence-list');
  const bar = document.querySelector('.player-bar');
  const a = document.querySelector('audio');
  window.__cur = [];
  let last = null;
  new MutationObserver(() => {
    const idx = Number(list.dataset.current);
    if (idx === last) return;
    last = idx;
    const ct = a.currentTime;
    requestAnimationFrame(() => {
      const r = document.querySelector(`.row[data-idx="${idx}"]`).getBoundingClientRect();
      window.__cur.push({
        idx, ct, top: r.top, bottom: r.bottom,
        barBottom: bar.getBoundingClientRect().bottom, vh: innerHeight,
      });
    });
  }).observe(list, { attributes: true, attributeFilter: ['data-current'] });
}"""


@pytest.fixture
def player(data_dir, audio_fixture, start_server, new_page):
    audio, duration = audio_fixture
    sentences = player_sentences(duration)
    seed_video(
        data_dir,
        PLAYER_VIDEO_ID,
        title="Fixture talk",
        duration=duration,
        sentences=sentences,
        audio=audio,
    )
    server = start_server()
    page = new_page(VIEWPORT)
    page.goto(f"{server.url}/#/v/{PLAYER_VIDEO_ID}")
    page.wait_for_selector(".row")
    page.wait_for_function("document.querySelector('audio').readyState >= 1")
    page.evaluate(LOG_JS)
    page.sentences = sentences
    page.duration = duration
    return page


def events(page, name=None):
    log = page.evaluate("window.__log")
    return [e for e in log if name is None or e["ev"] == name]


def wait_events(page, name, n, timeout=15000):
    page.wait_for_function(
        "([ev, n]) => window.__log.filter((e) => e.ev === ev).length >= n",
        arg=[name, n],
        timeout=timeout,
    )


def reset_log(page):
    page.evaluate("window.__log.length = 0")


def set_mode(page, mode):
    page.check(f"input[name=mode][value={mode}]")


def click_row(page, i, part="text"):
    page.click(f'.row[data-idx="{i}"] .{part}')


def current(page):
    return page.get_attribute("#sentence-list", "data-current")


def is_paused(page):
    return page.evaluate("document.querySelector('audio').paused")


PLAYING = ("playing", "❚❚ 暫停")
PAUSED = ("paused", "▶ 播放")


def toggle(page):
    """(data-state, label) of the single play/pause toggle (R22)."""
    state, label = page.evaluate(
        "(() => { const b = document.getElementById('btn-play');"
        " return [b.dataset.state, b.textContent]; })()"
    )
    return state, label


def press_pause(page):
    """Press the toggle while it shows 暫停 (the old 停止)."""
    assert toggle(page) == PLAYING
    page.click("#btn-play")
    assert toggle(page) == PAUSED


def test_fixture_covers_required_gaps(player):
    s = player.sentences
    gaps = [s[i + 1].start - s[i].end for i in range(len(s) - 1)]
    assert any(g == 0 for g in gaps)
    assert any(0 < g < 0.5 for g in gaps)
    assert any(g >= 0.7 for g in gaps)
    assert s[-1].clip_end == player.duration
    # the audio element has no native controls and the list is partly off-screen
    assert player.evaluate("document.querySelector('audio').controls") is False
    assert player.locator("#btn-stop").count() == 0  # R22: one toggle, no separate 停止
    assert toggle(player) == PAUSED
    rect = player.evaluate(
        "(() => { const r = document.querySelector('.row:last-child').getBoundingClientRect();"
        " return { top: r.top, vh: innerHeight }; })()"
    )
    assert rect["top"] > rect["vh"]


# 1. clicking a sentence starts playback at its clip_start
@pytest.mark.parametrize(
    "i,part", [(0, "text"), (1, "time"), (2, "text"), (3, "text"), (7, "time")]
)
def test_click_starts_at_clip_start(player, i, part):
    click_row(player, i, part)
    wait_events(player, "playing", 1)
    first = events(player, "playing")[0]
    assert abs(first["ct"] - player.sentences[i].clip_start) < 0.1, first
    assert current(player) == str(i)
    assert player.get_attribute(f'.row[data-idx="{i}"]', "class").split().count("current") == 1
    assert events(player, "play")[0]["state"] == "playing"


# 2. single-stop pauses right after clip_end
@pytest.mark.parametrize("i", [0, 1, 2, 3, 6])
def test_single_stop_pauses_at_clip_end(player, i):
    s = player.sentences[i]
    click_row(player, i)
    wait_events(player, "pause", 1)
    paused = events(player, "pause")[0]
    assert s.clip_end <= paused["ct"] <= s.clip_end + 0.1, (paused, s)
    time.sleep(0.8)
    assert len(events(player, "play")) == 1  # nothing restarted it
    assert is_paused(player)
    assert events(player, "play")[0]["state"] == "playing"
    assert (paused["state"], paused["label"]) == PAUSED  # back to 播放 once 單句停 ended
    assert toggle(player) == PAUSED


# 3a. repeat: 0.5 s pause between plays, replays from clip_start, stop ends it
def test_repeat_replays_after_half_second_and_stop_ends_it(player):
    s = player.sentences[1]
    set_mode(player, "repeat")
    click_row(player, 1)
    wait_events(player, "pause", 3)  # played, replayed twice
    log = [e for e in events(player) if e["ev"] in ("play", "pause")]
    pauses = [e for e in log if e["ev"] == "pause"]
    for pause in pauses[:3]:
        assert s.clip_end <= pause["ct"] <= s.clip_end + 0.1
        # the 0.5 s wait is pending: still shows 暫停
        assert (pause["state"], pause["label"]) == PLAYING
    for play in events(player, "play"):
        assert (play["state"], play["label"]) == PLAYING
    replays = 0
    for k, e in enumerate(log[:-1]):
        if e["ev"] == "pause":
            nxt = log[k + 1]
            assert nxt["ev"] == "play"
            assert 0.35 <= (nxt["t"] - e["t"]) / 1000 <= 0.65, nxt["t"] - e["t"]
            assert abs(nxt["ct"] - s.clip_start) < 0.1
            replays += 1
    assert replays >= 2

    # press 暫停 right after a pause (during the 0.5 s wait), then nothing may play again
    n_pauses = len(events(player, "pause"))
    wait_events(player, "pause", n_pauses + 1)
    assert is_paused(player)  # audio is paused, only the repeat wait is pending...
    press_pause(player)  # ...and the toggle still shows 暫停, then goes to 播放
    plays_after_stop = len(events(player, "play"))
    time.sleep(1.5)
    assert len(events(player, "play")) == plays_after_stop
    assert is_paused(player)
    assert toggle(player) == PAUSED


# 3b. repeat: clicking another sentence during the wait cancels the old repeat
def test_repeat_click_other_sentence_cancels_old_repeat(player):
    a, b = player.sentences[1], player.sentences[6]
    set_mode(player, "repeat")
    player.evaluate(
        """() => {
          document.querySelector('audio').addEventListener('pause', () => {
            setTimeout(() => document.querySelector('.row[data-idx="6"] .text').click(), 100);
          }, { once: true });
        }"""
    )
    click_row(player, 1)
    wait_events(player, "pause", 1)
    wait_events(player, "play", 3, timeout=15000)  # initial A, then B plays (>= 2 times)
    log = events(player)
    first_pause = next(k for k, e in enumerate(log) if e["ev"] == "pause")
    plays_after = [e for e in log[first_pause:] if e["ev"] == "play"]
    assert plays_after
    for e in plays_after:
        assert abs(e["ct"] - b.clip_start) < 0.1, e
        assert abs(e["ct"] - a.clip_start) > 0.5
    assert current(player) == "6"
    first = plays_after[0]
    assert (first["t"] - log[first_pause]["t"]) < 400  # B started at ~100 ms, not 500 ms


# 4. continuous: crosses boundaries without pausing, highlight follows and stays visible
def test_continuous_crosses_boundaries_and_scrolls(player):
    set_mode(player, "continuous")
    player.evaluate(CURRENT_JS)
    click_row(player, 1)  # crosses the gap-0 and the 0.8 s gap boundaries
    player.wait_for_function(
        "document.getElementById('sentence-list').dataset.current === '8'", timeout=20000
    )
    player.wait_for_timeout(100)
    assert events(player, "pause") == []
    seen = player.evaluate("window.__cur")
    assert [c["idx"] for c in seen] == list(range(1, 9))
    for c in seen:
        s = player.sentences[c["idx"]]
        if c["idx"] > 1:  # the first entry is the click itself (currentTime = clip_start)
            assert s.start <= c["ct"] <= s.start + 0.15, c
        assert c["top"] >= c["barBottom"] - 1 and c["bottom"] <= c["vh"] + 1, c
    press_pause(player)
    assert is_paused(player)


# 5. previous / next
def settle_on(page, i):
    """Click sentence i, wait until it has played to its end, then clear the event log."""
    reset_log(page)
    click_row(page, i)
    wait_events(page, "pause", 1)
    reset_log(page)


def press_and_check(page, button, expected_idx):
    page.click(button)
    wait_events(page, "playing", 1)
    assert current(page) == str(expected_idx)
    first = events(page, "playing")[0]
    assert abs(first["ct"] - page.sentences[expected_idx].clip_start) < 0.1, first
    wait_events(page, "pause", 1)  # let it finish before the next step


def test_prev_next(player):
    last = len(player.sentences) - 1
    settle_on(player, 1)
    press_and_check(player, "#btn-next", 2)
    settle_on(player, 0)
    press_and_check(player, "#btn-prev", 0)  # at the first sentence: stays
    settle_on(player, last)
    reset_log(player)
    press_and_check(player, "#btn-next", last)  # at the last sentence: stays
    reset_log(player)
    press_and_check(player, "#btn-prev", last - 1)


# 6. last sentence (clip_end == audio duration): stops, via the ended path
def test_last_sentence_single_stop(player):
    last = player.sentences[-1]
    click_row(player, len(player.sentences) - 1)
    wait_events(player, "pause", 1)
    pause = events(player, "pause")[0]
    assert last.clip_end - 0.05 <= pause["ct"] <= last.clip_end + 0.1, (pause, last)
    assert is_paused(player)
    time.sleep(1.0)
    assert len(events(player, "play")) == 1


# Without force_ended the stop is normally caught by the rAF/timeupdate check at currentTime ==
# duration, before the browser dispatches `ended`. force_ended disables those checks (init script +
# reload) so that only the `ended` listener can stop playback.
FORCE_ENDED_JS = """
const raf = window.requestAnimationFrame.bind(window);
window.requestAnimationFrame = (cb) =>
  new Error().stack.includes('player.js') ? 0 : raf(cb); // keep Playwright's own polling
const addListener = EventTarget.prototype.addEventListener;
EventTarget.prototype.addEventListener = function (type, ...rest) {
  if (type === 'timeupdate' && this instanceof HTMLMediaElement) return;
  return addListener.call(this, type, ...rest);
};
"""


@pytest.mark.parametrize("force_ended", [False, True])
def test_last_sentence_repeat_replays_via_ended(player, force_ended):
    last = player.sentences[-1]
    if force_ended:
        player.add_init_script(FORCE_ENDED_JS)
        player.reload()
        player.wait_for_selector(".row")
        player.wait_for_function("document.querySelector('audio').readyState >= 1")
        player.evaluate(LOG_JS)
    set_mode(player, "repeat")
    click_row(player, len(player.sentences) - 1)
    wait_events(player, "play", 2)
    log = events(player)
    pause = next(e for e in log if e["ev"] == "pause")
    replay = [e for e in log if e["ev"] == "play"][1]
    assert 0.35 <= (replay["t"] - pause["t"]) / 1000 <= 0.65
    assert abs(replay["ct"] - last.clip_start) < 0.1
    if force_ended:
        assert events(player, "ended"), "the ended event never fired"
    press_pause(player)


# switching mode during the 0.5 s repeat wait cancels the pending replay
def test_mode_switch_during_repeat_wait_cancels_replay(player):
    set_mode(player, "repeat")
    player.evaluate(
        """() => {
          document.querySelector('audio').addEventListener('pause', () => {
            setTimeout(() => {
              const r = document.querySelector('input[name=mode][value=single]');
              r.checked = true;
              r.dispatchEvent(new Event('change', { bubbles: true }));
            }, 100);
          }, { once: true });
        }"""
    )
    click_row(player, 1)
    wait_events(player, "pause", 1)
    player.wait_for_function(
        "document.querySelector('input[name=mode][value=single]').checked === true"
    )
    assert toggle(player) == PAUSED  # right after the switch: nothing playing, wait cancelled
    time.sleep(1.2)  # well past the 0.5 s delay
    assert len(events(player, "play")) == 1
    assert is_paused(player)
    assert toggle(player) == PAUSED


# ▶ 播放 in continuous mode resumes from the current position, not from clip_start
def test_continuous_play_resumes_from_current_position(player):
    s = player.sentences[1]
    set_mode(player, "continuous")
    click_row(player, 1)
    player.wait_for_function(
        "document.querySelector('audio').currentTime >= %f" % (s.clip_start + 0.7)
    )
    press_pause(player)
    pos = player.evaluate("document.querySelector('audio').currentTime")
    assert pos - s.clip_start > 0.5
    reset_log(player)
    player.click("#btn-play")  # shows 播放: resume from the current position
    wait_events(player, "play", 1)
    assert toggle(player) == PLAYING
    resumed = events(player, "play")[0]["ct"]
    assert abs(resumed - pos) < 0.05, (resumed, pos)
    assert abs(resumed - s.clip_start) > 0.5
    press_pause(player)


# continuous mode started near the end plays to the end of the audio: toggle goes back to 播放
def test_continuous_plays_to_end_and_toggle_shows_play(player):
    last = len(player.sentences) - 1
    set_mode(player, "continuous")
    click_row(player, last)
    wait_events(player, "play", 1)
    player.wait_for_function(
        "document.querySelector('audio').ended || document.querySelector('audio').paused",
        timeout=20000,
    )
    player.wait_for_function(
        "document.getElementById('btn-play').dataset.state === 'paused'", timeout=5000
    )
    assert toggle(player) == PAUSED
    assert player.evaluate(
        "(() => { const a = document.querySelector('audio'); return a.paused || a.ended; })()"
    )
    assert len(events(player, "play")) == 1  # nothing restarted it
    time.sleep(0.5)
    assert toggle(player) == PAUSED


# a lead-in left over from single/repeat mode must not pin the highlight after a restart
def test_continuous_play_after_single_mode_last_sentence_follows_playback(player):
    last = len(player.sentences) - 1
    click_row(player, last)  # 單句停: plays to the end, leaving the lead-in pinned to `last`
    wait_events(player, "pause", 1)
    set_mode(player, "continuous")
    # restart from an earlier time, as when the audio had really ended (▶ restarts it from 0)
    player.evaluate("document.querySelector('audio').currentTime = 0")
    reset_log(player)
    player.click("#btn-play")
    wait_events(player, "play", 1)
    player.wait_for_function("document.querySelector('audio').currentTime >= 1.2")
    ct, cur = player.evaluate(
        "[document.querySelector('audio').currentTime,"
        " document.getElementById('sentence-list').dataset.current]"
    )
    assert 1.2 <= ct < 2.1, ct  # inside sentence 0 (start 0.8, next start 2.2)
    expected = max(i for i, s in enumerate(player.sentences) if s.start <= ct)
    assert expected == 0
    assert cur == str(expected), (cur, ct)
    press_pause(player)


# play button + leaving the route
def test_play_button_and_leaving_route_pauses(player):
    set_mode(player, "single")
    click_row(player, 3)
    wait_events(player, "pause", 1)
    reset_log(player)
    player.click("#btn-play")  # plays the current sentence from its clip_start
    wait_events(player, "playing", 1)
    assert abs(events(player, "playing")[0]["ct"] - player.sentences[3].clip_start) < 0.1
    assert toggle(player) == PLAYING
    set_mode(player, "repeat")
    wait_events(player, "pause", 1)  # the wait begins
    player.evaluate("window.__audio = document.querySelector('audio')")
    player.evaluate("location.hash = '#/'")
    player.wait_for_selector("#history")
    time.sleep(1.0)
    assert player.evaluate("window.__audio.paused") is True
    assert player.evaluate("document.querySelector('audio')") is None


# R22: pressing 暫停 while the audio is playing (not only during the repeat wait)
def test_toggle_pauses_playback_and_play_restarts_current_sentence(player):
    s = player.sentences[3]
    set_mode(player, "repeat")
    click_row(player, 3)
    wait_events(player, "playing", 1)
    assert toggle(player) == PLAYING
    press_pause(player)
    assert is_paused(player)
    reset_log(player)
    time.sleep(1.0)  # no repeat after 暫停
    assert events(player, "play") == []
    assert toggle(player) == PAUSED
    player.click("#btn-play")  # 播放 in repeat mode: current sentence from clip_start
    wait_events(player, "playing", 1)
    assert abs(events(player, "playing")[0]["ct"] - s.clip_start) < 0.1
    assert toggle(player) == PLAYING
    press_pause(player)
