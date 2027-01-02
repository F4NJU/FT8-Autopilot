// SPDX-License-Identifier: GPL-3.0-or-later
#include "TxWatchdogClock.hpp"

#include <cassert>
#include <cstdio>

int main ()
{
  using namespace std::chrono;
  using Time = TxWatchdogClock::Time;
  static_assert (TxWatchdogClock::Clock::is_steady, "Use a monotonic clock");
  TxWatchdogClock timer;
  for (int offset = 0; offset < 60; ++offset) {
    auto const start = Time {} + seconds (offset);
    timer.reset (true, start);
    // Includes both TX and RX slots. An activation at :58 used to count
    // one minute after 2 seconds and two after only 62 seconds.
    for (int ms = 0; ms <= 240000; ms += 100) {
      auto const minutes = timer.elapsedMinutes (true, start + milliseconds (ms));
      assert (minutes == ms / 60000);
      assert ((minutes >= 2) == (ms >= 120000));
      assert ((minutes >= 4) == (ms >= 240000));
    }
    assert (timer.elapsedMinutes (true, start + milliseconds (240123)) == 4);
  }

  auto const t = Time {} + seconds (58);
  timer.reset (true, t);
  assert (timer.elapsedMinutes (true, t + seconds (182)) == 3);
  assert (timer.elapsedMinutes (true, t + milliseconds (239999)) == 3);
  assert (timer.elapsedMinutes (true, t + seconds (240)) == 4);

  // Explicit WSJT-X reset, e.g. a different transmitted message.
  timer.reset (true, t + seconds (241));
  assert (timer.elapsedMinutes (true, t + seconds (480)) == 3);
  assert (timer.elapsedMinutes (true, t + seconds (481)) == 4);

  // Leaving Enable Tx (or disabling the watchdog) clears the full interval.
  assert (timer.elapsedMinutes (false, t + seconds (482)) == 0);
  assert (timer.elapsedMinutes (false, t + hours (1)) == 0);
  assert (timer.elapsedMinutes (true, t + hours (2)) == 0);
  assert (timer.elapsedMinutes (true, t + hours (2) + seconds (60)) == 1);
  timer.reset (false, t + hours (3));
  timer.reset (true, t + hours (4));
  assert (timer.elapsedMinutes (true, t + hours (4) + seconds (1)) == 0);
  // A delayed event loop must not lose elapsed time.
  assert (timer.elapsedMinutes (true, t + hours (4) + seconds (305)) >= 4);
  std::puts ("AP1 watchdog OK: 60 start offsets, 120/240 s, resets and delayed ticks");
}
