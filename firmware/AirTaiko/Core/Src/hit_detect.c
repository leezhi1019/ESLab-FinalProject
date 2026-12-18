/**
 * @file    hit_detect.c
 * @brief   AirTaiko hit detector (v0). See hit_detect.h for the algorithm.
 *          Integer only, about 100 cycles per sample.
 */
#include "hit_detect.h"

#define WARMUP_SAMPLES     128U   /* ~0.3 s at 416 Hz to learn gravity          */
#define SPIKE_MAX_SAMPLES   12U   /* give up following a spike after ~29 ms     */
#define PEAK_HOLD_SAMPLES    4U   /* peak not beaten for 4 samples (~10 ms): done */
#define GYRO_MIN_MAX2   (1000L * 1000L)   /* (100 dps)^2 in (0.1 dps)^2: below this
                                              there was no real swing, skip the check */
/* "rotation is stopping": |w_now| < 0.75 * |w_recent_max|  <=>  100*now2 < 56*max2
 * (was 0.6: it rejected many real sideways stops, where the wrist keeps turning a bit) */
#define GYRO_STOP_NUM       56U
#define GYRO_STOP_DEN      100U
/* spike direction (fallback without a swing): |cos(angle to gravity)| > 0.5 counts as vertical */
#define COS2_NUM            25
#define COS2_DEN           100
/* rotation axis: |cos(axis, vertical)| > 0.5 (axis within 60 deg of vertical) -> KA */
#define AXIS_KA_COS          0.5f
#define STOP_MIN2     (1000L * 1000L)   /* stopped rotation must be > 100 dps to be used */
#define PRE_SPIKE_SAMPLES    3U          /* "before" = 3 samples (~7 ms) before the spike */
#define KA_MIN_SWING_DPS_DEFAULT  300U
#define STILL_W2      (200UL * 200UL)    /* still: turning slower than 20 dps          */
#define STILL_A_LO2   (940UL * 940UL)    /* still: |a| between 940 and 1060 mg          */
#define STILL_A_HI2   (1060UL * 1060UL)
#define STILL_SAMPLES 100U               /* ... for 100 samples in a row (~0.24 s)      */
#define DON_AFTER_KA_US     40000U   /* a DON may follow a KA after 40 ms            */
#define KA_RETURN_US       600000U   /* opposite KA within 600 ms = stick coming back */

static uint32_t sq(int32_t v) { return (uint32_t)(v * v); }

/* |cos| between a rotation vector w and the gravity vector g (|g| = gn) */
static float axis_cos(int32_t w0, int32_t w1, int32_t w2, const int32_t g[3], float gn)
{
  float ww = (float)w0 * w0 + (float)w1 * w1 + (float)w2 * w2;
  float wg = (float)w0 * g[0] + (float)w1 * g[1] + (float)w2 * g[2];
  if (ww <= 0.0f || gn <= 0.0f) return 0.0f;
  return __builtin_fabsf(wg) / (__builtin_sqrtf(ww) * gn);
}

void HitDetect_SetParams(HitDetector_t *d, uint16_t threshold_mg, uint16_t ka_threshold_mg, uint16_t refractory_ms)
{
  d->threshold_mg    = threshold_mg;
  d->ka_threshold_mg = ka_threshold_mg;
  d->refractory_us   = (uint32_t)refractory_ms * 1000U;
}

void HitDetect_SetKaMinSwing(HitDetector_t *d, uint16_t dps)
{
  uint32_t w = (uint32_t)dps * 10U;          /* 0.1 dps units */
  d->ka_min_swing2 = w * w;
}

void HitDetect_Init(HitDetector_t *d, uint16_t threshold_mg, uint16_t ka_threshold_mg, uint16_t refractory_ms)
{
  HitDetector_t zero = {0};
  *d = zero;
  d->use_gyro = 1;
  HitDetect_SetParams(d, threshold_mg, ka_threshold_mg, refractory_ms);
  HitDetect_SetKaMinSwing(d, KA_MIN_SWING_DPS_DEFAULT);
}

int HitDetect_Process(HitDetector_t *d, uint32_t t_us,
                      int16_t ax, int16_t ay, int16_t az,
                      int16_t gx, int16_t gy, int16_t gz,
                      HitResult_t *out)
{
  const int32_t a[3] = { ax, ay, az };

  /* ---- gravity estimate ---- */
  if (d->warmup == 0U)
  {
    for (int i = 0; i < 3; i++) d->g_x64[i] = a[i] * 64;
  }
  if (d->warmup < WARMUP_SAMPLES)
  {
    for (int i = 0; i < 3; i++) d->g_x64[i] += (a[i] * 64 - d->g_x64[i]) >> 4;   /* fast while warming up */
    d->warmup++;
    return 0;
  }

  /* ---- calibration requested by the game: plain average of the next samples ---- */
  if (d->calib_left)
  {
    for (int i = 0; i < 3; i++) d->calib_sum[i] += a[i];
    if (--d->calib_left == 0U)
    {
      for (int i = 0; i < 3; i++) d->g_x64[i] = d->calib_sum[i] * 64 / (int32_t)HIT_CALIB_SAMPLES;
      d->still_cnt = 0;
      d->n_calib++;
    }
    return 0;
  }

  int in_refractory = d->have_last_hit && (uint32_t)(t_us - d->last_hit_t_us) < d->refractory_us;

  /* Gravity ("which way is up") is only updated when the board is REALLY still:
   * turning slower than 20 dps and |a| within 1 g +- 60 mg for 0.24 s in a row.
   * Game log 2026-11-26: the old rule (update whenever turning < 50 dps) let the
   * slow hand motion between hits leak in; "up" drifted during play (DON spike
   * direction fell from 0.95 to 0.2), every DON became KA, and it only came back
   * after a 2 s pause. During play the hand is never still, so the "up" measured
   * at the last real rest is kept. */
  uint32_t w2 = sq(gx) + sq(gy) + sq(gz);
  uint32_t a2 = sq(a[0]) + sq(a[1]) + sq(a[2]);
  if (w2 < STILL_W2 && a2 > STILL_A_LO2 && a2 < STILL_A_HI2)
  {
    if (d->still_cnt < 0xFFFFU) d->still_cnt++;
    if (d->still_cnt >= STILL_SAMPLES)
      for (int i = 0; i < 3; i++) d->g_x64[i] += (a[i] * 64 - d->g_x64[i]) >> 4;   /* follow quickly */
  }
  else
  {
    d->still_cnt = 0;
  }

  int32_t g[3], dyn[3];
  for (int i = 0; i < 3; i++)
  {
    g[i]   = d->g_x64[i] / 64;
    dyn[i] = a[i] - g[i];
  }
  uint32_t mag2 = sq(dyn[0]) + sq(dyn[1]) + sq(dyn[2]);

  /* ---- gyro history (for the rotation that is stopped at the hit) ---- */
  d->wbuf[d->widx][0] = gx; d->wbuf[d->widx][1] = gy; d->wbuf[d->widx][2] = gz;
  uint8_t cur_idx = d->widx;
  d->widx = (uint8_t)((d->widx + 1U) & 31U);

  /* ---- gyro: decaying recent maximum of |w|^2 ---- */
  d->gyro_max2 -= d->gyro_max2 >> 4;          /* decay ~6 % per sample (half-life ~11 samples) */
  if (w2 > d->gyro_max2)
  {
    d->gyro_max2 = w2;
    d->gyro_max_w[0] = gx; d->gyro_max_w[1] = gy; d->gyro_max_w[2] = gz;
  }

  /* after a DON nothing is tracked during the refractory time (bounce).
   * After a KA we keep tracking: a DON may follow quickly, see below. */
  if (in_refractory && d->last_type == 1)
    return 0;

  /* a spike starts at the lower of the two thresholds; the type decides later
   * which threshold the peak really has to pass */
  uint32_t thr_start = (d->ka_threshold_mg < d->threshold_mg) ? d->ka_threshold_mg : d->threshold_mg;
  uint32_t thr2 = thr_start * thr_start;

  /* ---- start of a spike ---- */
  if (!d->in_spike)
  {
    if (mag2 > thr2)
    {
      d->in_spike   = 1;
      d->spike_len  = 0;
      d->since_peak = 0;
      d->peak_mag2  = 0;
      d->gyro_max2_at_start = d->gyro_max2;
      for (int i = 0; i < 3; i++) d->swing_w[i] = d->gyro_max_w[i];
      d->spike_start_idx = cur_idx;
    }
    else
    {
      return 0;
    }
  }

  /* ---- follow the spike to its peak ---- */
  d->spike_len++;
  if (mag2 > d->peak_mag2)
  {
    d->peak_mag2  = mag2;
    d->peak_t_us  = t_us;
    d->since_peak = 0;
    for (int i = 0; i < 3; i++) d->peak_dyn[i] = dyn[i];
  }
  else
  {
    d->since_peak++;
  }
  if (d->gyro_max2 > d->gyro_max2_at_start)
  {
    d->gyro_max2_at_start = d->gyro_max2;
    for (int i = 0; i < 3; i++) d->swing_w[i] = d->gyro_max_w[i];
  }

  /* the spike is over when |dyn| fell below 0.7 * peak, when the peak was not
   * beaten for a few samples (slow, rounded stops), or it lasted too long */
  int spike_over = ((uint64_t)mag2 * 2U < d->peak_mag2) || (d->since_peak >= PEAK_HOLD_SAMPLES) ||
                   (d->spike_len >= SPIKE_MAX_SAMPLES);
  if (!spike_over)
    return 0;

  d->in_spike = 0;

  /* ---- gyro check: the rotation must be stopping ---- */
  if (d->use_gyro && d->gyro_max2_at_start > (uint32_t)GYRO_MIN_MAX2)
  {
    uint64_t lhs = (uint64_t)w2 * GYRO_STOP_DEN;
    uint64_t rhs = (uint64_t)d->gyro_max2_at_start * GYRO_STOP_NUM;
    if (lhs >= rhs)
    {
      d->n_rejected_gyro++;
      return 0;           /* still rotating fast: start of a swing, not a stop */
    }
  }

  /* ---- classify by direction relative to gravity ---- */
  int64_t dot = (int64_t)d->peak_dyn[0] * g[0] + (int64_t)d->peak_dyn[1] * g[1] + (int64_t)d->peak_dyn[2] * g[2];
  uint64_t g2 = (uint64_t)sq(g[0]) + sq(g[1]) + sq(g[2]);
  uint64_t dot2 = (uint64_t)(dot < 0 ? -dot : dot);
  /* compare dot^2 / (|dyn|^2 |g|^2) with 0.36 without overflow: scale dot down first */
  uint64_t lhs = (dot2 / 1024U) * (dot2 / 1024U) * COS2_DEN;
  uint64_t rhs = ((uint64_t)d->peak_mag2 / 1024U) * (g2 / 1024U) * COS2_NUM;
  int vertical = lhs > rhs;

  /* peak magnitude in mg (integer square root) */
  uint32_t m = d->peak_mag2, r = 0, bit = 1UL << 30;
  while (bit > m) bit >>= 2;
  while (bit) { if (m >= r + bit) { m -= r + bit; r = (r >> 1) + bit; } else r >>= 1; bit >>= 2; }

  uint8_t type;
  uint8_t axis_cos_x100 = 255, swing_cos_x100 = 255;
  float gn = (g2 > 0) ? __builtin_sqrtf((float)g2) : 0.0f;

  /* signed direction of the stop spike: +1 = pushing straight up */
  float pn = __builtin_sqrtf((float)d->peak_mag2);
  float sc = (pn > 0.0f && gn > 0.0f) ? (float)dot / (pn * gn) : 0.0f;
  int8_t spike_cos_x100 = (int8_t)(sc * 100.0f + (sc >= 0.0f ? 0.5f : -0.5f));

  /* rotation stopped at the hit: w just before the spike minus w now */
  const int16_t *wb = d->wbuf[(uint8_t)((d->spike_start_idx - PRE_SPIKE_SAMPLES) & 31U)];
  int32_t sw[3] = { wb[0] - gx, wb[1] - gy, wb[2] - gz };
  uint64_t sw2 = (uint64_t)sq(sw[0]) + sq(sw[1]) + sq(sw[2]);

  if (d->gyro_max2_at_start > (uint32_t)GYRO_MIN_MAX2 && g2 > 0)
  {
    float cs = axis_cos(d->swing_w[0], d->swing_w[1], d->swing_w[2], g, gn);
    swing_cos_x100 = (uint8_t)(cs * 100.0f + 0.5f);
    /* use the stopped rotation when it is clear, else the fastest rotation */
    float c = (sw2 > (uint64_t)STOP_MIN2) ? axis_cos(sw[0], sw[1], sw[2], g, gn) : cs;
    axis_cos_x100 = (uint8_t)(c * 100.0f + 0.5f);
    if (c >= AXIS_KA_COS)
    {
      type = 2;                             /* KA: turned about a vertical axis   */
    }
    else
    {
      if (dot < 0) return 0;                /* top of a lift, pushing down: not a hit */
      type = 1;                             /* DON: turned about a horizontal axis */
    }
  }
  else
  {
    if (vertical && dot > 0)      type = 1;   /* DON: stopped a downward swing   */
    else if (vertical && dot < 0) return 0;   /* pushing down: not a stop, ignore */
    else                          type = 2;   /* KA: horizontal stop             */
  }

  /* each type has its own threshold */
  if (r < ((type == 1) ? d->threshold_mg : d->ka_threshold_mg))
    return 0;

  /* KA must follow a real swing: shaking the stick does not turn it fast */
  if (type == 2 && d->gyro_max2_at_start < d->ka_min_swing2)
  {
    d->n_rejected_shake++;
    return 0;
  }

  /* horizontal part of the spike (spike minus its component along gravity) */
  int32_t h[3] = { 0, 0, 0 };
  if (g2 > 0)
  {
    for (int i = 0; i < 3; i++)
      h[i] = d->peak_dyn[i] - (int32_t)((dot * g[i]) / (int64_t)g2);
  }

  /* refractory rules, measured from the previous hit to this peak */
  if (d->have_last_hit)
  {
    uint32_t since = d->peak_t_us - d->last_hit_t_us;
    if (type == 1)
    {
      if (d->last_type == 1 && since < d->refractory_us) return 0;   /* DON bounce          */
      if (d->last_type == 2 && since < DON_AFTER_KA_US)  return 0;   /* same spike as the KA */
    }
    else
    {
      if (since < d->refractory_us) return 0;                         /* bounce              */
      if (d->last_type == 2 && since < KA_RETURN_US)
      {
        int64_t hd = (int64_t)h[0] * d->last_ka_h[0] + (int64_t)h[1] * d->last_ka_h[1] +
                     (int64_t)h[2] * d->last_ka_h[2];
        if (hd < 0)                                                   /* opposite direction  */
        {
          d->n_rejected_return++;
          return 0;
        }
      }
    }
  }

  out->t_us    = d->peak_t_us;
  out->peak_mg = (r > 0xFFFFU) ? 0xFFFFU : (uint16_t)r;
  out->type    = type;
  out->axis_cos_x100  = axis_cos_x100;
  out->swing_cos_x100 = swing_cos_x100;
  out->spike_cos_x100 = spike_cos_x100;
  for (int i = 0; i < 3; i++)
    out->swing_w[i] = (int16_t)(sw[i] > 32767 ? 32767 : (sw[i] < -32768 ? -32768 : sw[i]));

  d->last_hit_t_us = d->peak_t_us;
  d->have_last_hit = 1;
  d->last_type     = type;
  if (type == 2)
    for (int i = 0; i < 3; i++) d->last_ka_h[i] = h[i];
  return 1;
}

void HitDetect_Calibrate(HitDetector_t *d)
{
  d->calib_left = HIT_CALIB_SAMPLES;
  d->calib_sum[0] = d->calib_sum[1] = d->calib_sum[2] = 0;
  d->in_spike = 0;            /* a spike that was being followed is dropped */
}
