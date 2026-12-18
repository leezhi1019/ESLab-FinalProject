# AirTaiko results (from the game logs)

143 game sessions, 13090 stick hits, 9979 of them matched to a note.

## DON / KA classification accuracy

| version | hits | accuracy | DON correct | KA correct |
|---|---|---|---|---|
| v1 spike direction | 216 | 71.3 % | 67.2 % | 77.3 % |
| v2 fastest rotation axis | 308 | 76.9 % | 63.3 % | 96.1 % |
| v3 stopped rotation axis | 843 | 86.4 % | 82.3 % | 92.2 % |
| v4 + still-only gravity | 3804 | 85.2 % | 85.2 % | 85.3 % |
| v5 + player calibration | 4808 | 92.9 % | 94.2 % | 91.5 % |

Same 4808 hits of v5: the board's fixed rule would get **83.7 %**, the per-player calibration gets **92.9 %**.

## Timing (hit time - note time, right drum only)

- 8828 hits, median **+4.3 ms**, middle 50 % from -14.8 to +23.4 ms, 90 % from -45.1 to +62.5 ms
- **88.1 %** within +-50 ms (GOOD window)

## BLE delivery jitter

- 13090 notifications: median **0.0 ms**, 95 % below **12.5 ms**, 99 % below 27.3 ms
- the game uses the board's own time stamp (clock sync), so this jitter does not change the judgement

## Judgements, v5 + player calibration

| GOOD | OK | BAD | wrong drum (ignored) | early (ignored) | one hand on a big note |
|---|---|---|---|---|---|
| 3872 | 521 | 74 | 341 | 45 | 323 |
