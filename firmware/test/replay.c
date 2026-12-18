/*
 * AirTaiko - run the firmware hit detector on a recorded CSV, on the PC.
 * Lets you tune the threshold without re-flashing the board.
 *
 *   sh build.sh                              (builds ./replay and runs the tests)
 *   ./replay ../../data/ka_xxx.csv                    defaults: DON 2500 mg, KA 2100 mg, 80 ms
 *   ./replay ../../data/ka_xxx.csv 2500 1500 80 300   DON 2500 mg, KA 1500 mg, refractory 80 ms,
 *                                                     KA needs a swing faster than 300 dps
 *
 * The CSV is the one written by tools/serial_logger.py: t_us,ax,ay,az,gx,gy,gz
 */
#include <stdio.h>
#include <stdlib.h>
#include "hit_detect.h"

int main(int argc, char **argv)
{
  if (argc < 2) {
    fprintf(stderr, "usage: %s file.csv [don_threshold_mg] [ka_threshold_mg] [refractory_ms] [ka_min_swing_dps]\n", argv[0]);
    return 1;
  }
  int thr = argc > 2 ? atoi(argv[2]) : 2500;
  int ka  = argc > 3 ? atoi(argv[3]) : 2100;
  int ref = argc > 4 ? atoi(argv[4]) : 80;
  int swing = argc > 5 ? atoi(argv[5]) : 300;

  FILE *f = fopen(argv[1], "r");
  if (!f) { perror(argv[1]); return 1; }

  HitDetector_t d;
  HitDetect_Init(&d, (uint16_t)thr, (uint16_t)ka, (uint16_t)ref);
  HitDetect_SetKaMinSwing(&d, (uint16_t)swing);

  char line[256];
  unsigned long t0 = 0, n = 0;
  int n_don = 0, n_ka = 0;
  if (!fgets(line, sizeof(line), f)) { fclose(f); return 1; }   /* header */

  while (fgets(line, sizeof(line), f)) {
    unsigned long t; int ax, ay, az, gx, gy, gz;
    if (sscanf(line, "%lu,%d,%d,%d,%d,%d,%d", &t, &ax, &ay, &az, &gx, &gy, &gz) != 7) continue;
    if (n++ == 0) t0 = t;
    HitResult_t r;
    if (HitDetect_Process(&d, (uint32_t)t, (int16_t)ax, (int16_t)ay, (int16_t)az,
                          (int16_t)gx, (int16_t)gy, (int16_t)gz, &r)) {
      printf("%9.3f s  %-3s  peak %5u mg  axis %4.2f\n", (r.t_us - t0) / 1e6, r.type == 1 ? "DON" : "KA", r.peak_mg,
             r.axis_cos_x100 == 255 ? -1.0 : r.axis_cos_x100 / 100.0);
      if (r.type == 1) n_don++; else n_ka++;
    }
  }
  fclose(f);
  printf("\n%lu samples, %d hits (DON %d, KA %d), rejected: gyro %u, shake %u\n"
         "DON threshold %d mg, KA threshold %d mg, KA swing > %d dps, refractory %d ms\n", n, n_don + n_ka, n_don, n_ka,
         d.n_rejected_gyro, d.n_rejected_shake, thr, ka, swing, ref);
  return 0;
}
