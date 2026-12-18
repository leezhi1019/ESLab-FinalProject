/**
 * @file    imu_lsm6dsl.c
 * @brief   LSM6DSL accelerometer + gyroscope driver on I2C2 for AirTaiko.
 *
 * Register values from the LSM6DSL datasheet (DS11443) and AN5040.
 */
#include "main.h"
#include "imu_lsm6dsl.h"
#include "cmsis_os.h"

extern I2C_HandleTypeDef hi2c2;

#define LSM6DSL_ADDR          0xD4   /* 8-bit I2C address (SA0 = 0)                     */

#define REG_DRDY_PULSE_CFG_G  0x0B   /* bit7 DRDY_PULSED: data-ready as a 75 us pulse   */
#define REG_INT1_CTRL         0x0D   /* bit0 INT1_DRDY_XL                                */
#define REG_WHO_AM_I          0x0F   /* = 0x6A                                           */
#define REG_CTRL1_XL          0x10   /* accelerometer ODR / full scale                   */
#define REG_CTRL2_G           0x11   /* gyroscope ODR / full scale                       */
#define REG_CTRL3_C           0x12   /* BDU, IF_INC, SW_RESET                            */
#define REG_OUTX_L_G          0x22   /* OUTX_L_G .. OUTZ_H_XL: 12 bytes, gyro then accel */

static int wr(uint8_t reg, uint8_t val)
{
  return (HAL_I2C_Mem_Write(&hi2c2, LSM6DSL_ADDR, reg, I2C_MEMADD_SIZE_8BIT, &val, 1, 10) == HAL_OK) ? 0 : -1;
}

static int rd(uint8_t reg, uint8_t *buf, uint16_t len)
{
  return (HAL_I2C_Mem_Read(&hi2c2, LSM6DSL_ADDR, reg, I2C_MEMADD_SIZE_8BIT, buf, len, 10) == HAL_OK) ? 0 : -1;
}

int IMU_Init(void)
{
  uint8_t id = 0;
  int err = 0;

  if (rd(REG_WHO_AM_I, &id, 1) != 0)
    return -1;

  /* Software reset: the sensor keeps its registers across an MCU reset */
  wr(REG_CTRL3_C, 0x01);
  osDelay(20);

  /* CTRL3_C: BDU = 1 (bit6), IF_INC = 1 (bit2) */
  err |= wr(REG_CTRL3_C, 0x44);

  /* CTRL1_XL: ODR_XL = 0110 (416 Hz), FS_XL = 01 (+-16 g)  -> 0110 01 00 = 0x64
   * A stopped swing easily exceeds +-2 g, so we need the large range. */
  err |= wr(REG_CTRL1_XL, 0x64);

  /* CTRL2_G: ODR_G = 0110 (416 Hz), FS_G = 11 (+-2000 dps) -> 0110 11 00 = 0x6C */
  err |= wr(REG_CTRL2_G, 0x6C);

  /* Data-ready as a pulse instead of a level (no lock-up if one read is missed) */
  err |= wr(REG_DRDY_PULSE_CFG_G, 0x80);

  /* INT1_CTRL: accelerometer data-ready on INT1 -> PD11 / EXTI11 */
  err |= wr(REG_INT1_CTRL, 0x01);

  /* Dummy read so the first data-ready edge is generated */
  uint8_t b[12];
  (void)rd(REG_OUTX_L_G, b, sizeof(b));

  return err ? -1 : id;
}

int IMU_Read(int16_t *ax, int16_t *ay, int16_t *az,
             int16_t *gx, int16_t *gy, int16_t *gz)
{
  uint8_t b[12];

  if (rd(REG_OUTX_L_G, b, sizeof(b)) != 0)
    return -1;

  int16_t rgx = (int16_t)((uint16_t)b[1]  << 8 | b[0]);
  int16_t rgy = (int16_t)((uint16_t)b[3]  << 8 | b[2]);
  int16_t rgz = (int16_t)((uint16_t)b[5]  << 8 | b[4]);
  int16_t rax = (int16_t)((uint16_t)b[7]  << 8 | b[6]);
  int16_t ray = (int16_t)((uint16_t)b[9]  << 8 | b[8]);
  int16_t raz = (int16_t)((uint16_t)b[11] << 8 | b[10]);

  /* +-16 g: 0.488 mg/LSB  (max 16000 mg, fits int16) */
  *ax = (int16_t)((int32_t)rax * 488 / 1000);
  *ay = (int16_t)((int32_t)ray * 488 / 1000);
  *az = (int16_t)((int32_t)raz * 488 / 1000);

  /* +-2000 dps: 70 mdps/LSB -> 0.1 dps units = raw * 70 / 100 (max 20000, fits int16) */
  *gx = (int16_t)((int32_t)rgx * 70 / 100);
  *gy = (int16_t)((int32_t)rgy * 70 / 100);
  *gz = (int16_t)((int32_t)rgz * 70 / 100);
  return 0;
}
