/**
 * @file    App/gatt_db.h
 * @brief   AirTaiko - GATT service of one drumstick.
 *
 * Service  TAIKO        a17a0000-7a1c-4b2e-9f3d-5c6e7f8a9b00
 *   HIT      a17a0001-...  Read/Notify  19 bytes, little endian:
 *              uint8  stick     0 = left, 1 = right
 *              uint8  type      1 = DON, 2 = KA
 *              uint16 peak_mg   hit strength
 *              uint32 t_us      board time of the hit (microseconds)
 *              uint16 seq       hit counter (detect lost notifications)
 *              uint8  axis_cos  |cos| stopped-rotation axis vs vertical x100 (255 = unknown)
 *              int16  wx wy wz  stopped rotation [0.1 dps]
 *              uint8  swing_cos |cos| fastest-rotation axis vs vertical x100
 *              int8   spike_cos signed cos of the stop spike vs up x100  (19 bytes in total)
 *   CONFIG   a17a0002-...  Read/Write   9 bytes, little endian:
 *              uint16 threshold_mg (DON), uint16 refractory_ms, uint8 mode (0 game, 1 log),
 *              uint16 ka_threshold_mg (KA), uint16 ka_min_swing_dps (KA)
 *            A shorter write only changes the first fields.
 */
#ifndef GATT_DB_H
#define GATT_DB_H

#include <stdint.h>
#include "bluenrg_def.h"

#define HIT_CHAR_LEN     19U
#define CONFIG_CHAR_LEN   9U

extern uint16_t TaikoServHandle;
extern uint16_t HitCharHandle;
extern uint16_t ConfigCharHandle;

tBleStatus Add_Taiko_Service(void);
tBleStatus Hit_Update(uint8_t stick, uint8_t type, uint16_t peak_mg, uint32_t t_us, uint16_t seq,
                      uint8_t axis_cos_x100, const int16_t swing_w[3],
                      uint8_t swing_cos_x100, int8_t spike_cos_x100);
tBleStatus Config_Update(uint16_t threshold_mg, uint16_t refractory_ms, uint8_t mode, uint16_t ka_threshold_mg,
                         uint16_t ka_min_swing_dps);

#endif /* GATT_DB_H */
