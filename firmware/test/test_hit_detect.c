/* Host-side test of hit_detect.c with synthetic swings (built by build.sh).
 * gcc -I../AirTaiko/Core/Inc test_hit_detect.c ../AirTaiko/Core/Src/hit_detect.c -lm */
#include <stdio.h>
#include <math.h>
#include "hit_detect.h"

static HitDetector_t d;
static uint32_t t = 0;
static int hits = 0, last_type = 0;
static uint32_t last_t = 0;

static void feed(double ax, double ay, double az, double gx, double gy, double gz)
{
  HitResult_t r;
  if (HitDetect_Process(&d, t, (int16_t)ax, (int16_t)ay, (int16_t)az,
                        (int16_t)gx, (int16_t)gy, (int16_t)gz, &r)) {
    hits++; last_type = r.type; last_t = r.t_us;
    printf("  HIT t=%7.1f ms type=%s peak=%u mg\n", r.t_us / 1000.0, r.type == 1 ? "DON" : "KA", r.peak_mg);
  }
  t += 2404;   /* 416 Hz */
}

static void rest(int n) { for (int i = 0; i < n; i++) feed(0, 0, 1000, 0, 0, 0); }

/* A swing: rotation ramps up over 'acc_n' samples (with a mild push spike in
 * direction -dir), holds, then stops abruptly with a strong spike along +dir. */
static int  stop_len = 8;        /* samples the stop lasts */
static double w_left = 0.0;      /* fraction of rotation left at the end of the stop */
static void swing(double dx, double dy, double dz, double push_mg, double stop_mg,
                  double wx, double wy, double wz)
{
  for (int i = 0; i < 25; i++) {           /* ~60 ms speeding up */
    double s = sin(M_PI * i / 25.0), w = (i + 1) / 25.0 * 4000;   /* up to 400 dps */
    feed(-dx * push_mg * s, -dy * push_mg * s, 1000 - dz * push_mg * s, wx * w, wy * w, wz * w);
  }
  for (int i = 0; i < stop_len; i++) {     /* stop */
    double s = sin(M_PI * i / stop_len), w = 4000 * (1 - (1 - w_left) * (i + 1) / stop_len);
    feed(dx * stop_mg * s, dy * stop_mg * s, 1000 + dz * stop_mg * s, wx * w, wy * w, wz * w);
  }
}

#define CHECK(cond, msg) do { if (cond) printf("PASS: %s\n", msg); else { printf("FAIL: %s\n", msg); fails++; } } while (0)

int main(void)
{
  int fails = 0;
  HitDetect_Init(&d, 2500, 2100, 80);
  rest(200);

  printf("down swing (stop pushes +z):\n");
  hits = 0; swing(0, 0, 1, 2000, 6000, 1, 0, 0); rest(100);
  CHECK(hits == 1 && last_type == 1, "down swing -> 1 DON");

  printf("side swing (stop pushes +x):\n");
  hits = 0; swing(1, 0, 0, 2000, 6000, 0, 0, 1); rest(100);
  CHECK(hits == 1 && last_type == 2, "side swing -> 1 KA");

  printf("strong push at swing start (should not count):\n");
  hits = 0; swing(1, 0, 0, 4000, 1500, 0, 0, 1); rest(100);
  CHECK(hits == 0, "swing-start spike only -> no hit");

  printf("soft down swing below threshold:\n");
  hits = 0; swing(0, 0, 1, 500, 1800, 1, 0, 0); rest(100);
  CHECK(hits == 0, "below threshold -> no hit");

  printf("two fast hits 50 ms apart (second inside refractory):\n");
  hits = 0; swing(0, 0, 1, 1000, 6000, 1, 0, 0);
  for (int i = 0; i < 5; i++) feed(0, 0, 1000 + 5000 * sin(M_PI * i / 5.0), 0, 0, 0);
  rest(100);
  CHECK(hits == 1, "bounce inside refractory ignored");

  printf("hit timing = peak time:\n");
  hits = 0; uint32_t t0 = t; swing(0, 0, 1, 1000, 6000, 1, 0, 0); rest(50);
  double expect_ms = (t0 + (25 + 4) * 2404) / 1000.0;   /* peak at i = 4 of the stop */
  CHECK(hits == 1 && fabs(last_t / 1000.0 - expect_ms) < 0.01, "reported time is the peak sample");


  printf("weak side swing, 2350 mg (KA threshold 2100):\n");
  hits = 0; swing(1, 0, 0, 800, 2350, 0, 0, 1); rest(100);
  CHECK(hits == 1 && last_type == 2, "weak sideways stop -> KA");

  printf("weak down swing, 2300 mg (DON threshold 2500):\n");
  hits = 0; swing(0, 0, 1, 800, 2300, 1, 0, 0); rest(100);
  CHECK(hits == 0, "weak downward stop below DON threshold -> no hit");

  printf("side swing, wrist keeps 55 %% of its rotation:\n");
  w_left = 0.55; hits = 0; swing(1, 0, 0, 1000, 4000, 0, 0, 1); rest(100); w_left = 0.0;
  CHECK(hits == 1 && last_type == 2, "sideways stop with leftover rotation -> KA");

  printf("slow rounded stop (24 samples ~58 ms), delay after the peak:\n");
  stop_len = 24; hits = 0; uint32_t ts = t; uint32_t confirm_t = 0;
  {
    /* same as swing() but record when the hit is reported */
    for (int i = 0; i < 25; i++) { double sv = sin(M_PI * i / 25.0), w = (i + 1) / 25.0 * 4000;
      feed(0, 0, 1000 - 1000 * sv, w, 0, 0); }
    for (int i = 0; i < stop_len; i++) { double sv = sin(M_PI * i / stop_len), w = 4000 * (1 - (i + 1.0) / stop_len);
      int before = hits; feed(0, 0, 1000 + 5000 * sv, w, 0, 0); if (hits > before) confirm_t = t - 2404; }
    rest(50);
  }
  stop_len = 8;
  double delay_ms = (confirm_t - last_t) / 1000.0;
  printf("  peak at %.1f ms after start, reported %.1f ms after the peak\n", (last_t - ts) / 1000.0, delay_ms);
  CHECK(hits == 1 && delay_ms <= 10.0, "hit reported within 10 ms of its peak");

  printf("casual shaking side to side, little rotation (should not be KA):\n");
  hits = 0;
  for (int i = 0; i < 416; i++) {          /* 1 s of 4 Hz shaking, +-3500 mg, +-120 dps */
    double ph = 2 * M_PI * 4.0 * i / 416.0;
    feed(3500 * sin(ph), 0, 1000, 0, 0, 1200 * cos(ph));
  }
  rest(100);
  CHECK(hits == 0, "shaking without a real swing -> no hit");

  printf("KA, then the stick comes back (opposite direction) 250 ms later:\n");
  rest(150); hits = 0;
  swing(1, 0, 0, 1000, 4000, 0, 0, 1); rest(60);
  swing(-1, 0, 0, 1000, 4000, 0, 0, -1); rest(150);
  CHECK(hits == 1 && last_type == 2, "return swing after KA -> ignored");

  printf("two KAs in the same direction 300 ms apart:\n");
  rest(150); hits = 0;
  swing(1, 0, 0, 1000, 4000, 0, 0, 1); rest(90);
  swing(1, 0, 0, 1000, 4000, 0, 0, 1); rest(150);
  CHECK(hits == 2, "repeated KA in the same direction -> 2 hits");

  printf("KA (wind-up) followed by a DON ~60 ms later:\n");
  rest(150); hits = 0; int types[4] = {0}; 
  {
    int before;
    swing(1, 0, 0, 800, 3500, 0, 0, 1);
    before = hits; types[0] = last_type;
    for (int i = 0; i < 16; i++) feed(0, 0, 1000, 3000, 0, 0);       /* ~38 ms, rotating down */
    for (int i = 0; i < 8; i++) { double sv = sin(M_PI * i / 8.0), w = 3000 * (1 - (i + 1) / 8.0);
      feed(0, 0, 1000 + 6000 * sv, w, 0, 0); }
    rest(150);
    (void)before;
  }
  CHECK(hits == 2 && types[0] == 2 && last_type == 1, "DON right after a KA is not blocked");

  printf("slanted downward hit, 55 deg from vertical:\n");
  rest(150); hits = 0;
  swing(0.819, 0, 0.574, 1000, 6000, 1, 0, 0); rest(150);
  CHECK(hits == 1 && last_type == 1, "slanted DON (55 deg) -> DON");

  printf("DON with the stick slanted at the stop (spike 70 deg from vertical), axis horizontal:\n");
  rest(150); hits = 0;
  swing(0.940, 0, 0.342, 1000, 6000, 0, 1, 0); rest(150);   /* turns about y (horizontal) */
  CHECK(hits == 1 && last_type == 1, "slanted-stop DON classified by rotation axis -> DON");

  printf("KA whose stop spike has a vertical part (45 deg), axis vertical:\n");
  rest(150); hits = 0;
  swing(0.707, 0, 0.707, 1000, 4000, 0, 0, 1); rest(150);   /* turns about z (vertical) */
  CHECK(hits == 1 && last_type == 2, "KA with tilted spike classified by rotation axis -> KA");

  printf("top of a lift (DON axis, spike pushing down) is not a hit:\n");
  rest(150); hits = 0;
  swing(0, 0, -1, 500, 4000, 1, 0, 0); rest(150);
  CHECK(hits == 0, "lift stop pushing down -> ignored");

  printf("DON flick while the hand is still coming back sideways (alternating play):\n");
  rest(150); hits = 0;
  for (int i = 0; i < 25; i++) {             /* speeding up: pitch about x, plus steady yaw about z */
    double w = (i + 1) / 25.0 * 4000;
    feed(0, 0, 1000 - 800 * sin(M_PI * i / 25.0), w, 0, 3000);
  }
  for (int i = 0; i < 8; i++) {              /* the flick stops, the sideways motion goes on */
    double sv = sin(M_PI * i / 8.0), w = 4000 * (1 - (i + 1) / 8.0);
    feed(0, 0, 1000 + 6000 * sv, w, 0, 3000);
  }
  for (int i = 0; i < 20; i++) feed(0, 0, 1000, 0, 0, 3000 * (1 - i / 20.0));
  rest(150);
  CHECK(hits == 1 && last_type == 1, "DON + sideways return -> DON (axis of the stopped rotation)");

  printf("KA stop while the wrist keeps nodding a little:\n");
  rest(150); hits = 0;
  for (int i = 0; i < 25; i++) {
    double w = (i + 1) / 25.0 * 4000;
    feed(-800 * sin(M_PI * i / 25.0), 0, 1000, 1500, 0, w);
  }
  for (int i = 0; i < 8; i++) {
    double sv = sin(M_PI * i / 8.0), w = 4000 * (1 - (i + 1) / 8.0);
    feed(4000 * sv, 0, 1000, 1500, 0, w);
  }
  rest(150);
  CHECK(hits == 1 && last_type == 2, "KA + steady nodding -> KA");

  printf("many KAs, hand moving in between (never really still), then a single DON:\n");
  rest(150); hits = 0;
  for (int k = 0; k < 16; k++) {
    swing(1, 0, 0, 1000, 4000, 0, 0, 1);
    /* bringing the hand back: at the turnaround it turns slowly (< 50 dps) while it
       accelerates hard - the old gravity rule sampled exactly these moments */
    for (int i = 0; i < 40; i++) feed(0, 0, 1000, 0, 0, 800);
    for (int i = 0; i < 30; i++) feed(-1200, 0, 1000, 0, 0, 150);
  }
  int ka_hits = hits; hits = 0;
  swing(0, 0, 1, 1000, 6000, 1, 0, 0);
  for (int i = 0; i < 40; i++) feed(0, 0, 1000, 0, 0, 800);
  CHECK(ka_hits >= 14 && hits == 1 && last_type == 1, "DON after a KA section is still DON (up does not drift)");
  rest(150);

  printf("board picked up, held on its side (up = +x), hand trembling 26-30 dps:\n");
  for (int pass = 0; pass < 2; pass++) {
    rest(150); hits = 0;
    for (int i = 0; i < 300; i++) {          /* ~0.7 s held in the ready position */
      double ph = 2 * M_PI * 5.0 * i / 416.0;
      if (pass == 1 && i == 100) HitDetect_Calibrate(&d);   /* the game asks for it */
      feed(1000 + 20 * sin(3 * ph), 15 * cos(ph), 0, 300 * sin(ph), 260 * cos(ph), 0);
    }
    for (int i = 0; i < 25; i++) {           /* sideways swing: turns about x (= vertical now) */
      double sv = sin(M_PI * i / 25.0), w = (i + 1) / 25.0 * 4000;
      feed(1000, -1000 * sv, 0, w, 0, 0);
    }
    for (int i = 0; i < 8; i++) {
      double sv = sin(M_PI * i / 8.0), w = 4000 * (1 - (i + 1) / 8.0);
      feed(1000, 4000 * sv, 0, w, 0, 0);
    }
    for (int i = 0; i < 150; i++) feed(1000, 0, 0, 0, 0, 0);
    if (pass == 0)
      CHECK(!(hits == 1 && last_type == 2), "without calibration the old 'up' (flat) is kept -> the KA is lost");
    else
      CHECK(hits == 1 && last_type == 2 && d.n_calib == 1, "after calibration in the ready position -> KA");
    for (int i = 0; i < 300; i++) feed(0, 0, 1000, 0, 0, 0);   /* put it back flat (still -> up = z again) */
  }

  printf("no hits while calibrating:\n");
  rest(150); hits = 0; HitDetect_Calibrate(&d);
  swing(0, 0, 1, 1000, 6000, 1, 0, 0);       /* 33 samples, all inside the 128-sample window */
  rest(150);
  CHECK(hits == 0, "a swing during calibration is not a hit");
  hits = 0; swing(0, 0, 1, 1000, 6000, 1, 0, 0); rest(100);
  CHECK(hits == 1 && last_type == 1, "after calibration (flat) a down swing is DON again");

  printf("rejections: gyro %u, shake %u, return %u\n", d.n_rejected_gyro, d.n_rejected_shake, d.n_rejected_return);
  printf(fails ? "\n%d FAILED\n" : "\nALL PASSED\n", fails);
  return fails != 0;
}
