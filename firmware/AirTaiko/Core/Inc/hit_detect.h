/**
 * @file    hit_detect.h
 * @brief   AirTaiko hit detector (v0). Pure C, no HAL / RTOS, so it can also be
 *          compiled and tested on a PC with recorded CSV data.
 *
 * Idea: when a swing stops in the air, the stick decelerates hard and the
 * accelerometer shows a short spike. We
 *   1. remove gravity with a slow moving average of each axis,
 *   2. start a hit when the gravity-removed magnitude exceeds a threshold,
 *   3. follow the spike to its peak and use the PEAK time as the hit time
 *      (so soft and hard hits get the same timing),
 *   4. check with the gyroscope that the rotation is STOPPING (angular rate now
 *      is well below its recent maximum). The start of a swing also gives an
 *      acceleration spike, but there the rotation is speeding up -> ignored,
 *   5. classify DON / KA from the ROTATION AXIS of the swing (gyroscope):
 *      a downward swing turns about a horizontal axis (nodding) -> DON,
 *      a sideways swing turns about a vertical axis (shaking the head) -> KA.
 *      (Until 2026-11-26 the spike direction was used, but in alternating
 *      DON/KA play the stick is slanted at the stop and 12 of 33 DONs were
 *      taken as KA. The rotation axis does not depend on that slant.)
 *      2026-11-26 (game log): in alternating DON/KA play a DON is "come back
 *      from the side" + "flick down" at the same time, so the FASTEST rotation of
 *      the swing was mixed (axis 0.58-0.79, like a KA) and 15 of 28 DONs became
 *      KA. Now the axis of the rotation that is STOPPED at the hit is used:
 *      w(just before the spike) - w(end of the spike). A sideways motion that
 *      keeps going through the stop cancels out.
 *      A DON-axis stop that pushes DOWN is the top of a lift, not a hit.
 *      Without a real swing (< 100 dps) the spike direction is used as before.
 *   6. refractory rules (tested 2026-11-19 in the game):
 *      - after a DON, ignore everything for refractory_ms (stick bounce),
 *      - after a KA, a DON may follow after only 40 ms (the KA was often the
 *        wind-up of the DON swing and used to block the real DON),
 *      - after a KA, a KA in the OPPOSITE horizontal direction within 600 ms
 *        is the stick coming back to the middle, not a new hit.
 *
 * DON and KA have separate thresholds: a sideways stop is usually weaker than
 * a downward one (tested 2026-11-19: DON 2500 mg, KA 2100 mg).
 * KA also needs a real swing before the stop (angular rate above ka_min_swing):
 * casual shaking moves the stick without turning it much, and gave false KAs.
 *
 * All thresholds are first guesses. Record data in MODE_LOG and tune them.
 */
#ifndef HIT_DETECT_H
#define HIT_DETECT_H

#include <stdint.h>

typedef struct {
  /* parameters */
  uint16_t threshold_mg;      /* DON threshold */
  uint16_t ka_threshold_mg;   /* KA threshold (sideways stops are weaker) */
  uint32_t ka_min_swing2;     /* KA: (min angular rate before the stop)^2, (0.1 dps)^2 */
  uint32_t refractory_us;
  uint8_t  use_gyro;          /* 1 = require the rotation to be stopping */

  /* gravity estimate, mg * 64 (fixed point); updated only while really still */
  int32_t  g_x64[3];
  uint16_t warmup;
  uint16_t still_cnt;         /* consecutive "really still" samples */

  /* recent maximum of |gyro|^2 with exponential decay, and that gyro vector */
  uint32_t gyro_max2;
  int16_t  gyro_max_w[3];

  /* spike tracking */
  uint8_t  in_spike;
  uint8_t  spike_len;
  uint8_t  since_peak;        /* samples since the current peak */
  uint32_t peak_mag2;
  int32_t  peak_dyn[3];
  uint32_t peak_t_us;
  uint32_t gyro_max2_at_start;
  int16_t  swing_w[3];        /* fastest rotation of this swing (axis), 0.1 dps */
  int16_t  wbuf[32][3];       /* last 32 gyro samples (ring buffer) */
  uint8_t  widx;              /* next write position in wbuf */
  uint8_t  spike_start_idx;   /* wbuf position of the first spike sample */

  /* refractory */
  uint32_t last_hit_t_us;
  uint8_t  have_last_hit;
  uint8_t  last_type;         /* 1 = DON, 2 = KA */
  int32_t  last_ka_h[3];      /* horizontal direction of the last KA spike [mg] */

  /* calibration on request (2026-12-10): average the next CALIB samples as "up" */
  uint16_t calib_left;        /* samples still to average, 0 = not calibrating */
  int32_t  calib_sum[3];
  uint32_t n_calib;           /* finished calibrations (main.c prints the result) */

  /* statistics (for tuning) */
  uint32_t n_rejected_gyro;   /* spikes rejected because rotation was not stopping */
  uint32_t n_rejected_shake;  /* KA candidates rejected: no real swing before (shaking) */
  uint32_t n_rejected_return; /* KA rejected: stick coming back after a KA */
} HitDetector_t;

typedef struct {
  uint32_t t_us;
  uint16_t peak_mg;
  uint8_t  type;          /* 1 = DON, 2 = KA */
  uint8_t  axis_cos_x100; /* |cos| stopped-rotation axis vs vertical, x100 (255 = unknown) -> used */
  uint8_t  swing_cos_x100;/* |cos| fastest-rotation axis vs vertical, x100 (255 = no swing) */
  int8_t   spike_cos_x100;/* signed cos of the stop spike vs up, x100 (+100 = straight up) */
  int16_t  swing_w[3];    /* stopped rotation w_before - w_after [0.1 dps] (for tuning) */
} HitResult_t;

void HitDetect_Init(HitDetector_t *d, uint16_t threshold_mg, uint16_t ka_threshold_mg, uint16_t refractory_ms);
void HitDetect_SetParams(HitDetector_t *d, uint16_t threshold_mg, uint16_t ka_threshold_mg, uint16_t refractory_ms);
void HitDetect_SetKaMinSwing(HitDetector_t *d, uint16_t dps);   /* default 300 dps, 0 = off */

/* Re-learn "which way is up" now: the next HIT_CALIB_SAMPLES samples (~0.3 s) are
 * averaged as gravity, no hits meanwhile. The game asks for this before every song
 * while the players hold the sticks still in the ready position (2026-12-15: "up"
 * kept from the last time the board was really still - e.g. lying on the table -
 * made DON/KA wrong in a different way every session). */
#define HIT_CALIB_SAMPLES 128U
void HitDetect_Calibrate(HitDetector_t *d);

/* Feed one sample (accel in mg, gyro in 0.1 dps).
 * Returns 1 and fills *out when a hit is confirmed, else 0.
 * A hit is reported a few samples after its peak (usually within ~10 ms). */
int HitDetect_Process(HitDetector_t *d, uint32_t t_us,
                      int16_t ax, int16_t ay, int16_t az,
                      int16_t gx, int16_t gy, int16_t gz,
                      HitResult_t *out);

#endif /* HIT_DETECT_H */
