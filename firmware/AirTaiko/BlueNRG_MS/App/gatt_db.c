/**
 * @file    App/gatt_db.c
 * @brief   AirTaiko - GATT service of one drumstick (see gatt_db.h).
 */
#include <string.h>
#include "bluenrg_def.h"
#include "gatt_db.h"
#include "bluenrg_conf.h"
#include "bluenrg_gatt_aci.h"

#define PUT_LE16(buf, val)  do { (buf)[0] = (uint8_t)(val); (buf)[1] = (uint8_t)((val) >> 8); } while (0)
#define PUT_LE32(buf, val)  do { PUT_LE16(buf, (val) & 0xFFFFU); PUT_LE16((buf) + 2, (val) >> 16); } while (0)

/* uuid_15 is the first (most significant) byte of the UUID string;
 * BlueNRG wants the UUID in little endian, so it is stored reversed. */
#define COPY_UUID_128(uuid_struct, uuid_15, uuid_14, uuid_13, uuid_12, uuid_11, uuid_10, uuid_9, uuid_8, uuid_7, uuid_6, uuid_5, uuid_4, uuid_3, uuid_2, uuid_1, uuid_0) \
do {\
    uuid_struct[0] = uuid_0; uuid_struct[1] = uuid_1; uuid_struct[2] = uuid_2; uuid_struct[3] = uuid_3; \
    uuid_struct[4] = uuid_4; uuid_struct[5] = uuid_5; uuid_struct[6] = uuid_6; uuid_struct[7] = uuid_7; \
    uuid_struct[8] = uuid_8; uuid_struct[9] = uuid_9; uuid_struct[10] = uuid_10; uuid_struct[11] = uuid_11; \
    uuid_struct[12] = uuid_12; uuid_struct[13] = uuid_13; uuid_struct[14] = uuid_14; uuid_struct[15] = uuid_15; \
} while(0)

/* a17aXXXX-7a1c-4b2e-9f3d-5c6e7f8a9b00 */
#define COPY_TAIKO_UUID(uuid, id)  COPY_UUID_128(uuid, 0xa1,0x7a,0x00,(id), 0x7a,0x1c, 0x4b,0x2e, 0x9f,0x3d, 0x5c,0x6e,0x7f,0x8a,0x9b,0x00)

uint16_t TaikoServHandle;
uint16_t HitCharHandle;
uint16_t ConfigCharHandle;

tBleStatus Add_Taiko_Service(void)
{
  tBleStatus ret;
  uint8_t uuid[16];

  /* 1 record for the service + 3 records per characteristic (decl, value, CCCD) */
  COPY_TAIKO_UUID(uuid, 0x00);
  ret = aci_gatt_add_serv(UUID_TYPE_128, uuid, PRIMARY_SERVICE, 1 + 3 * 2, &TaikoServHandle);
  if (ret != BLE_STATUS_SUCCESS) return ret;

  /* HIT: notify + read */
  COPY_TAIKO_UUID(uuid, 0x01);
  ret = aci_gatt_add_char(TaikoServHandle, UUID_TYPE_128, uuid, HIT_CHAR_LEN,
                          CHAR_PROP_NOTIFY | CHAR_PROP_READ,
                          ATTR_PERMISSION_NONE,
                          GATT_DONT_NOTIFY_EVENTS,
                          16, 0, &HitCharHandle);
  if (ret != BLE_STATUS_SUCCESS) return ret;

  /* CONFIG: read + write. GATT_NOTIFY_ATTRIBUTE_WRITE -> EVT_BLUE_GATT_ATTRIBUTE_MODIFIED
   * on every write. isVariable = 1 so shorter writes are accepted too. */
  COPY_TAIKO_UUID(uuid, 0x02);
  ret = aci_gatt_add_char(TaikoServHandle, UUID_TYPE_128, uuid, CONFIG_CHAR_LEN,
                          CHAR_PROP_READ | CHAR_PROP_WRITE | CHAR_PROP_WRITE_WITHOUT_RESP,
                          ATTR_PERMISSION_NONE,
                          GATT_NOTIFY_ATTRIBUTE_WRITE,
                          16, 1, &ConfigCharHandle);
  return ret;
}

/* Updating the value also sends a notification if the PC enabled it (CCCD) */
tBleStatus Hit_Update(uint8_t stick, uint8_t type, uint16_t peak_mg, uint32_t t_us, uint16_t seq,
                      uint8_t axis_cos_x100, const int16_t swing_w[3],
                      uint8_t swing_cos_x100, int8_t spike_cos_x100)
{
  uint8_t buf[HIT_CHAR_LEN];
  buf[0] = stick;
  buf[1] = type;
  PUT_LE16(buf + 2, peak_mg);
  PUT_LE32(buf + 4, t_us);
  PUT_LE16(buf + 8, seq);
  buf[10] = axis_cos_x100;
  PUT_LE16(buf + 11, (uint16_t)swing_w[0]);
  PUT_LE16(buf + 13, (uint16_t)swing_w[1]);
  PUT_LE16(buf + 15, (uint16_t)swing_w[2]);
  buf[17] = swing_cos_x100;
  buf[18] = (uint8_t)spike_cos_x100;
  return aci_gatt_update_char_value(TaikoServHandle, HitCharHandle, 0, sizeof(buf), buf);
}

tBleStatus Config_Update(uint16_t threshold_mg, uint16_t refractory_ms, uint8_t mode, uint16_t ka_threshold_mg,
                         uint16_t ka_min_swing_dps)
{
  uint8_t buf[CONFIG_CHAR_LEN];
  PUT_LE16(buf, threshold_mg);
  PUT_LE16(buf + 2, refractory_ms);
  buf[4] = mode;
  PUT_LE16(buf + 5, ka_threshold_mg);
  PUT_LE16(buf + 7, ka_min_swing_dps);
  return aci_gatt_update_char_value(TaikoServHandle, ConfigCharHandle, 0, sizeof(buf), buf);
}
