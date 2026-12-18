/**
  ******************************************************************************
  * @file    app_bluenrg_ms.c
  * @brief   AirTaiko - BlueNRG-MS initialization and BLE processing.
  *          Based on our HW4 version of the X-CUBE-BLE1 SensorDemo, with the
  *          accelerometer service replaced by the drumstick service (gatt_db.c).
  ******************************************************************************
  */
#include <stdio.h>
#include <string.h>
#include "app_bluenrg_ms.h"
#include "hci.h"
#include "hci_le.h"
#include "hci_tl.h"
#include "link_layer.h"
#include "sensor.h"
#include "gatt_db.h"
#include "compiler.h"
#include "bluenrg_utils.h"
#include "b_l475e_iot01a1.h"
#include "bluenrg_gap.h"
#include "bluenrg_gap_aci.h"
#include "bluenrg_gatt_aci.h"
#include "bluenrg_hal_aci.h"
#include "bluenrg_l2cap_aci.h"
#include "sm.h"
#include "taiko_app.h"

/* Connection interval we ask the PC for: 7.5 - 15 ms (units of 1.25 ms).
 * macOS usually grants 15 ms; Windows / Linux may grant 7.5 ms. */
#define CONN_INTERVAL_MIN    6U     /*  7.5 ms */
#define CONN_INTERVAL_MAX   12U     /* 15.0 ms */
#define CONN_TIMEOUT_10MS  400U     /*  4 s supervision timeout */

uint8_t bnrg_expansion_board = IDB04A1;
uint8_t bdaddr[BDADDR_SIZE];
uint8_t stick_id = STICK_LEFT;

volatile TaikoConfig_t taiko_cfg = {
  .threshold_mg  = HIT_THRESHOLD_MG_DEFAULT,
  .refractory_ms = HIT_REFRACTORY_MS_DEFAULT,
  .mode          = MODE_GAME,
  .ka_threshold_mg = KA_THRESHOLD_MG_DEFAULT,
  .ka_min_swing_dps = KA_MIN_SWING_DPS_DEFAULT,
};
static volatile uint8_t config_writeback_pending = 0;
volatile uint32_t taiko_calib_req = 0;     /* +1 for every calibrate command */

static void User_Init(void);

/* Called once from main() before the scheduler starts */
void MX_BlueNRG_MS_Init(void)
{
  uint16_t service_handle, dev_name_char_handle, appearance_char_handle;
  uint8_t  bdaddr_len_out;
  uint8_t  hwVersion;
  uint16_t fwVersion;
  int ret;

  User_Init();

  printf("\r\n===== AirTaiko drumstick firmware =====\r\n");
  printf("[APP] Stick: %s (hold USER button during reset for the right stick)\r\n",
         stick_id == STICK_RIGHT ? "RIGHT" : "LEFT");

  hci_init(user_notify, NULL);

  /* get the BlueNRG HW and FW versions */
  getBlueNRGVersion(&hwVersion, &fwVersion);

  /* Reset BlueNRG again, aci_hal_write_config_data() must be the first command after reset */
  hci_reset();
  HAL_Delay(100);

  printf("[BLE] BlueNRG-MS HW ver 0x%02X, FW ver 0x%04X\r\n", hwVersion, fwVersion);
  if (hwVersion > 0x30) {   /* BlueNRG-MS (SPBTLE-RF on the IoT node) */
    bnrg_expansion_board = IDB05A1;
  }

  ret = aci_hal_read_config_data(CONFIG_DATA_RANDOM_ADDRESS, BDADDR_SIZE, &bdaddr_len_out, bdaddr);
  if (ret) {
    printf("[BLE] Read static random address failed\r\n");
  }
  if ((bdaddr[5] & 0xC0) != 0xC0) {
    printf("[BLE] Static random address not well formed\r\n");
    while(1);
  }

  ret = aci_gatt_init();
  if (ret) {
    printf("[BLE] GATT_Init failed\r\n");
  }

  /* GAP peripheral role (we are the server, the PC is the central/client) */
  if (bnrg_expansion_board == IDB05A1) {
    ret = aci_gap_init_IDB05A1(GAP_PERIPHERAL_ROLE_IDB05A1, 0, BLE_DEVICE_NAME_LEN, &service_handle, &dev_name_char_handle, &appearance_char_handle);
  } else {
    ret = aci_gap_init_IDB04A1(GAP_PERIPHERAL_ROLE_IDB04A1, &service_handle, &dev_name_char_handle, &appearance_char_handle);
  }
  if (ret != BLE_STATUS_SUCCESS) {
    printf("[BLE] GAP_Init failed\r\n");
  }

  ret = aci_gatt_update_char_value(service_handle, dev_name_char_handle, 0, BLE_DEVICE_NAME_LEN, (uint8_t *)ble_device_name);
  if (ret) {
    printf("[BLE] Set device name failed\r\n");
    while(1);
  }

  /* No pairing needed: our characteristics have no security requirements */
  ret = aci_gap_set_auth_requirement(MITM_PROTECTION_NOT_REQUIRED, OOB_AUTH_DATA_ABSENT, NULL,
                                     7, 16, DONOT_USE_FIXED_PIN_FOR_PAIRING, 123456, NO_BONDING);
  if (ret) {
    printf("[BLE] aci_gap_set_auth_requirement failed\r\n");
  }

  ret = Add_Taiko_Service();
  if (ret == BLE_STATUS_SUCCESS) {
    printf("[BLE] Taiko service added (serv 0x%04X, hit 0x%04X, config 0x%04X)\r\n",
           TaikoServHandle, HitCharHandle, ConfigCharHandle);
  } else {
    printf("[BLE] Error while adding Taiko service: 0x%02x\r\n", ret);
    while(1);
  }

  Config_Update(taiko_cfg.threshold_mg, taiko_cfg.refractory_ms, taiko_cfg.mode, taiko_cfg.ka_threshold_mg,
                  taiko_cfg.ka_min_swing_dps);

  aci_hal_set_tx_power_level(1, 4);

  printf("[BLE] MAC %02X:%02X:%02X:%02X:%02X:%02X\r\n",
         bdaddr[5], bdaddr[4], bdaddr[3], bdaddr[2], bdaddr[1], bdaddr[0]);
}

/*
 * Called by TASK_BLE (the only task that talks to the BlueNRG):
 *  - starts advertising after boot / after a disconnection
 *  - processes the BLE events (connection, disconnection, GATT writes)
 *  - asks the PC for a short connection interval after connecting
 */
void MX_BlueNRG_MS_Process(void)
{
  if (set_connectable)
  {
    Set_DeviceConnectable();
    set_connectable = 0;
  }

  hci_user_evt_proc();

  if (conn_param_request_pending && connected)
  {
    conn_param_request_pending = 0;
    tBleStatus ret = aci_l2cap_connection_parameter_update_request(connection_handle,
                         CONN_INTERVAL_MIN, CONN_INTERVAL_MAX, 0, CONN_TIMEOUT_10MS);
    printf("[BLE] Requested connection interval 7.5-15 ms (status 0x%02X)\r\n", ret);
  }

  if (config_writeback_pending)
  {
    config_writeback_pending = 0;
    Config_Update(taiko_cfg.threshold_mg, taiko_cfg.refractory_ms, taiko_cfg.mode, taiko_cfg.ka_threshold_mg,
                  taiko_cfg.ka_min_swing_dps);
  }
}

/* The PC wrote the CONFIG characteristic: uint16 threshold_mg (DON), uint16 refractory_ms,
 * uint8 mode, uint16 ka_threshold_mg (KA), uint16 ka_min_swing_dps (KA).
 * A shorter write only changes the first fields. */
void Taiko_ConfigWritten(const uint8_t *data, uint8_t len)
{
  if (len == 1U && data[0] == CONFIG_CMD_CALIBRATE)
  {
    taiko_calib_req++;
    config_writeback_pending = 1;          /* put the full 9-byte config back */
    printf("[BLE] Calibrate request\r\n");
    return;
  }
  if (len >= 2)
  {
    uint16_t thr = (uint16_t)(data[0] | (data[1] << 8));
    if (thr < 500U)   thr = 500U;      /* below 0.5 g everything would be a hit */
    if (thr > 15000U) thr = 15000U;
    taiko_cfg.threshold_mg = thr;
  }
  if (len >= 4)
  {
    uint16_t ref = (uint16_t)(data[2] | (data[3] << 8));
    if (ref < 20U)  ref = 20U;
    if (ref > 500U) ref = 500U;
    taiko_cfg.refractory_ms = ref;
  }
  if (len >= 5)
  {
    taiko_cfg.mode = (data[4] == MODE_LOG) ? MODE_LOG : MODE_GAME;
  }
  if (len >= 7)
  {
    uint16_t ka = (uint16_t)(data[5] | (data[6] << 8));
    if (ka < 500U)   ka = 500U;
    if (ka > 15000U) ka = 15000U;
    taiko_cfg.ka_threshold_mg = ka;
  }
  if (len >= 9)
  {
    uint16_t sw = (uint16_t)(data[7] | (data[8] << 8));
    if (sw > 2000U) sw = 2000U;      /* 0 turns the check off */
    taiko_cfg.ka_min_swing_dps = sw;
  }
  config_writeback_pending = 1;

  printf("[BLE] Config: DON %u mg, KA %u mg / swing %u dps, refractory %u ms, mode %s\r\n",
         taiko_cfg.threshold_mg, taiko_cfg.ka_threshold_mg, taiko_cfg.ka_min_swing_dps, taiko_cfg.refractory_ms,
         taiko_cfg.mode == MODE_LOG ? "LOG" : "GAME");
}

static void User_Init(void)
{
  BSP_LED_Init(LED2);

  /* Read the USER button before enabling its interrupt: held during reset -> right stick */
  BSP_PB_Init(BUTTON_KEY, BUTTON_MODE_GPIO);
  HAL_Delay(5);
  if (BSP_PB_GetState(BUTTON_KEY))
  {
    stick_id = STICK_RIGHT;
    memcpy(ble_device_name, "TAIKO-R", BLE_DEVICE_NAME_LEN + 1);
  }
  BSP_PB_Init(BUTTON_KEY, BUTTON_MODE_EXTI);

  /* USART1 -> ST-LINK virtual COM port, used by printf and the raw log */
  BSP_COM_Init(COM1);
  if (hcom_uart[COM1].Init.BaudRate != LOG_UART_BAUD)
  {
    hcom_uart[COM1].Init.BaudRate = LOG_UART_BAUD;
    (void)HAL_UART_Init(&hcom_uart[COM1]);
  }
}

/* USER button (after boot): toggle the raw-data log mode */
void BSP_PB_Callback(Button_TypeDef Button)
{
  static uint32_t last_ms = 0;
  uint32_t now = HAL_GetTick();
  (void)Button;
  if (now - last_ms < 300U)          /* debounce */
    return;
  last_ms = now;
  taiko_cfg.mode = (taiko_cfg.mode == MODE_LOG) ? MODE_GAME : MODE_LOG;
  config_writeback_pending = 1;
}
