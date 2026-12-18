/**
 * @file    App/sensor.c
 * @brief   AirTaiko - BLE GAP/GATT event handling (connection, disconnection, writes).
 *
 * user_notify() is the callback the BlueNRG stack calls for every event.
 * It runs inside hci_user_evt_proc(), i.e. inside TASK_BLE.
 */
#include <stdio.h>
#include <string.h>
#include "sensor.h"
#include "gatt_db.h"
#include "taiko_app.h"
#include "b_l475e_iot01a1.h"
#include "bluenrg_conf.h"
#include "bluenrg_gap.h"
#include "bluenrg_gap_aci.h"
#include "hci_le.h"
#include "hci_const.h"
#include "bluenrg_aci_const.h"
#include "bluenrg_gatt_aci.h"

#define ADV_INTERVAL_MIN_MS  100
#define ADV_INTERVAL_MAX_MS  200

extern uint8_t bnrg_expansion_board;

char ble_device_name[BLE_DEVICE_NAME_LEN + 1] = "TAIKO-L";

volatile uint8_t  set_connectable            = 1;
volatile uint16_t connection_handle          = 0;
volatile uint32_t connected                  = 0;
volatile uint8_t  conn_param_request_pending = 0;
volatile uint16_t conn_interval_x1_25ms      = 0;

static void GAP_ConnectionComplete_CB(uint8_t addr[6], uint16_t handle, uint16_t interval);
static void GAP_DisconnectionComplete_CB(void);
static void Attribute_Modified_CB(uint16_t handle, uint8_t len, uint8_t *data);

/* Start advertising so the PC can find and connect to us */
void Set_DeviceConnectable(void)
{
  tBleStatus ret;
  char local_name[1 + BLE_DEVICE_NAME_LEN];

  local_name[0] = AD_TYPE_COMPLETE_LOCAL_NAME;
  memcpy(local_name + 1, ble_device_name, BLE_DEVICE_NAME_LEN);

  hci_le_set_scan_resp_data(0, NULL);

  ret = aci_gap_set_discoverable(ADV_DATA_TYPE,
                                 (ADV_INTERVAL_MIN_MS * 1000) / 625,
                                 (ADV_INTERVAL_MAX_MS * 1000) / 625,
                                 STATIC_RANDOM_ADDR, NO_WHITE_LIST_USE,
                                 sizeof(local_name), local_name, 0, NULL, 0, 0);
  if (ret == BLE_STATUS_SUCCESS)
    printf("[BLE] Advertising as \"%s\"\r\n", ble_device_name);
  else
    printf("[BLE] aci_gap_set_discoverable failed: 0x%02x\r\n", ret);
}

void user_notify(void * pData)
{
  hci_uart_pckt *hci_pckt = pData;
  hci_event_pckt *event_pckt = (hci_event_pckt*)hci_pckt->data;

  if (hci_pckt->type != HCI_EVENT_PKT)
    return;

  switch (event_pckt->evt)
  {
  case EVT_DISCONN_COMPLETE:                       /* GAP disconnection */
    GAP_DisconnectionComplete_CB();
    break;

  case EVT_LE_META_EVENT:
    {
      evt_le_meta_event *evt = (void *)event_pckt->data;
      if (evt->subevent == EVT_LE_CONN_COMPLETE)   /* GAP connection */
      {
        evt_le_connection_complete *cc = (void *)evt->data;
        GAP_ConnectionComplete_CB(cc->peer_bdaddr, cc->handle, cc->interval);
      }
      else if (evt->subevent == EVT_LE_CONN_UPDATE_COMPLETE)   /* new connection interval */
      {
        evt_le_connection_update_complete *cu = (void *)evt->data;
        if (cu->status == 0)
        {
          conn_interval_x1_25ms = cu->interval;
          printf("[BLE] Connection interval is now %u.%02u ms\r\n",
                 (unsigned)(cu->interval * 125U / 100U), (unsigned)(cu->interval * 125U % 100U));
        }
      }
    }
    break;

  case EVT_VENDOR:
    {
      evt_blue_aci *blue_evt = (void*)event_pckt->data;
      if (blue_evt->ecode == EVT_BLUE_GATT_ATTRIBUTE_MODIFIED)   /* GATT write */
      {
        if (bnrg_expansion_board == IDB05A1) {
          evt_gatt_attr_modified_IDB05A1 *am = (void*)blue_evt->data;
          Attribute_Modified_CB(am->attr_handle, am->data_length, am->att_data);
        } else {
          evt_gatt_attr_modified_IDB04A1 *am = (void*)blue_evt->data;
          Attribute_Modified_CB(am->attr_handle, am->data_length, am->att_data);
        }
      }
    }
    break;
  }
}

static void GAP_ConnectionComplete_CB(uint8_t addr[6], uint16_t handle, uint16_t interval)
{
  connected = 1;
  connection_handle = handle;
  conn_interval_x1_25ms = interval;
  conn_param_request_pending = 1;      /* TASK_BLE asks for a shorter interval */
  BSP_LED_On(LED2);
  printf("[BLE] Connected to %02X:%02X:%02X:%02X:%02X:%02X, interval %u.%02u ms\r\n",
         addr[5], addr[4], addr[3], addr[2], addr[1], addr[0],
         (unsigned)(interval * 125U / 100U), (unsigned)(interval * 125U % 100U));
}

static void GAP_DisconnectionComplete_CB(void)
{
  connected = 0;
  set_connectable = 1;      /* TASK_BLE will start advertising again */
  conn_param_request_pending = 0;
  BSP_LED_Off(LED2);
  printf("[BLE] Disconnected\r\n");
}

/* The PC wrote one of our characteristics.
 * The value attribute handle is the characteristic handle + 1. */
static void Attribute_Modified_CB(uint16_t handle, uint8_t len, uint8_t *data)
{
  if (handle == ConfigCharHandle + 1 && len >= 1)
  {
    Taiko_ConfigWritten(data, len);
  }
}
