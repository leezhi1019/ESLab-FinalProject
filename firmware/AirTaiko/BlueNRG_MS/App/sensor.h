/**
 * @file    App/sensor.h
 * @brief   AirTaiko - BLE GAP/GATT event handling (connection, disconnection, writes).
 */
#ifndef SENSOR_H
#define SENSOR_H

#include <stdint.h>

#define IDB04A1 0
#define IDB05A1 1

/* Advertised name: exactly 7 characters (GAP device-name length set in aci_gap_init).
 * "TAIKO-L" or "TAIKO-R", chosen at boot (see taiko_app.h). */
#define BLE_DEVICE_NAME_LEN   7
extern char ble_device_name[BLE_DEVICE_NAME_LEN + 1];

#define BDADDR_SIZE        6

extern volatile uint8_t  set_connectable;
extern volatile uint16_t connection_handle;
extern volatile uint8_t  conn_param_request_pending;   /* ask the PC for a short connection interval */
extern volatile uint16_t conn_interval_x1_25ms;        /* current connection interval, 1.25 ms units */

void Set_DeviceConnectable(void);
void user_notify(void * pData);

#endif /* SENSOR_H */
