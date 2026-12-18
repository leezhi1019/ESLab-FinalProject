/**
 * @file    taiko_app.h
 * @brief   AirTaiko - settings and data types shared by TASK_SENSOR, TASK_DSP,
 *          TASK_BLE and the BLE callbacks.
 */
#ifndef TAIKO_APP_H
#define TAIKO_APP_H

#include <stdint.h>

/* ---------------- Stick identity ----------------
 * Hold the blue USER button while pressing RESET -> right stick ("TAIKO-R").
 * Otherwise the board is the left stick ("TAIKO-L"). */
#define STICK_LEFT    0U
#define STICK_RIGHT   1U
extern uint8_t stick_id;

/* ---------------- Hit types ---------------- */
#define HIT_DON       1U   /* swing down, stop  (red note)  */
#define HIT_KA        2U   /* swing sideways, stop (blue note) */

/* ---------------- Run modes ---------------- */
#define MODE_GAME     0U   /* only hit events (BLE + one UART line per hit)   */
#define MODE_LOG      1U   /* also stream every raw sample as CSV over UART    */

/* ---------------- Default detection parameters ---------------- */
#define HIT_THRESHOLD_MG_DEFAULT    2500U   /* DON: gravity-removed |a| at the peak     */
#define KA_MIN_SWING_DPS_DEFAULT     300U   /* KA: angular rate the swing must reach (no shaking) */
#define KA_THRESHOLD_MG_DEFAULT     2100U   /* KA: sideways stops are weaker (1800 was too sensitive, 2500 too high) */
#define HIT_REFRACTORY_MS_DEFAULT     80U   /* no new hit within this time             */

/* UART baud rate for printf and the raw log (set the PC terminal to the same).
 * The ST-LINK virtual COM port on this board did not work at 921600, so we stay
 * at 115200 and send the raw log as compact binary frames (see main.c). */
#define LOG_UART_BAUD   115200U

/* Binary raw-log frame (MODE_LOG), 19 bytes, little endian:
 *   0xA5 0x5A | uint32 t_us | int16 ax ay az gx gy gz | uint8 xor of bytes 2..17 */
#define LOGFRAME_SYNC0  0xA5U
#define LOGFRAME_SYNC1  0x5AU
#define LOGFRAME_LEN    19U

/* One IMU sample, produced by TASK_SENSOR at 416 Hz */
typedef struct {
  uint32_t t_us;           /* time of the data-ready interrupt, microseconds */
  int16_t  ax, ay, az;     /* acceleration [mg]                              */
  int16_t  gx, gy, gz;     /* angular rate [0.1 dps]                         */
} ImuSample_t;

/* One detected hit, produced by TASK_DSP, sent by TASK_BLE */
typedef struct {
  uint32_t t_us;           /* time of the acceleration peak, microseconds    */
  uint16_t peak_mg;        /* peak gravity-removed |a| [mg] (hit strength)   */
  uint16_t seq;            /* running hit counter                            */
  uint8_t  type;           /* HIT_DON or HIT_KA                              */
  uint8_t  axis_cos_x100;  /* stopped-rotation axis vs vertical, |cos| x100 (used, 255 = unknown) */
  uint8_t  swing_cos_x100; /* fastest-rotation axis vs vertical, |cos| x100  */
  int8_t   spike_cos_x100; /* stop spike vs up, signed cos x100              */
  int16_t  swing_w[3];     /* stopped rotation [0.1 dps]                     */
} HitEvent_t;

/* Runtime configuration (written by the PC through the CONFIG characteristic) */
typedef struct {
  uint16_t threshold_mg;      /* DON threshold */
  uint16_t refractory_ms;
  uint8_t  mode;
  uint16_t ka_threshold_mg;   /* KA threshold  */
  uint16_t ka_min_swing_dps;  /* KA: minimum swing speed before the stop */
} TaikoConfig_t;

extern volatile TaikoConfig_t taiko_cfg;
extern volatile uint32_t connected;      /* 1 while a central is connected */

/* Writing this single byte to CONFIG asks the board to re-learn "up" (calibrate).
 * taiko_calib_req is incremented; TASK_DSP starts HitDetect_Calibrate(). */
#define CONFIG_CMD_CALIBRATE 0xCAU
extern volatile uint32_t taiko_calib_req;

/* Called from the BLE callback when the PC writes the CONFIG characteristic */
void Taiko_ConfigWritten(const uint8_t *data, uint8_t len);

#endif /* TAIKO_APP_H */
