/**
 * @file    imu_lsm6dsl.h
 * @brief   LSM6DSL accelerometer + gyroscope driver on I2C2 for AirTaiko.
 *
 * 416 Hz output data rate, +-16 g, +-2000 dps.
 * Data-ready is routed to INT1 (PD11 / EXTI11) as a 75 us pulse, so a missed
 * read can never leave the line stuck high.
 */
#ifndef IMU_LSM6DSL_H
#define IMU_LSM6DSL_H

#include <stdint.h>

#define IMU_ODR_HZ   416U

int IMU_Init(void);   /* returns WHO_AM_I (0x6A) or -1 on I2C error */

/* Read one sample (gyro + accel, 12 bytes in one I2C transfer).
 * ax..az in mg, gx..gz in 0.1 dps. Returns 0 on success, -1 on I2C error. */
int IMU_Read(int16_t *ax, int16_t *ay, int16_t *az,
             int16_t *gx, int16_t *gy, int16_t *gz);

#endif /* IMU_LSM6DSL_H */
