/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.c
  * @brief          : Main program body
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */
/* Includes ------------------------------------------------------------------*/
#include "main.h"
#include "cmsis_os.h"
#include "app_bluenrg_ms.h"

/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */
#include <stdio.h>
#include <string.h>
#include "taiko_app.h"
#include "imu_lsm6dsl.h"
#include "hit_detect.h"
#include "gatt_db.h"
#include "sensor.h"
#include "hci.h"
#include "b_l475e_iot01a1.h"
#include "bluenrg_def.h"
/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/
/* USER CODE BEGIN PTD */

/* USER CODE END PTD */

/* Private define ------------------------------------------------------------*/
/* USER CODE BEGIN PD */

/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/
/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/
I2C_HandleTypeDef hi2c2;

/* Definitions for TASK_SENSOR */
osThreadId_t TASK_SENSORHandle;
const osThreadAttr_t TASK_SENSOR_attributes = {
  .name = "TASK_SENSOR",
  .stack_size = 512 * 4,
  .priority = (osPriority_t) osPriorityHigh,
};
/* Definitions for TASK_DSP */
osThreadId_t TASK_DSPHandle;
const osThreadAttr_t TASK_DSP_attributes = {
  .name = "TASK_DSP",
  .stack_size = 1024 * 4,
  .priority = (osPriority_t) osPriorityAboveNormal,
};
/* Definitions for TASK_BLE */
osThreadId_t TASK_BLEHandle;
const osThreadAttr_t TASK_BLE_attributes = {
  .name = "TASK_BLE",
  .stack_size = 1024 * 4,
  .priority = (osPriority_t) osPriorityNormal,
};
/* Definitions for bleMutex (not needed any more: only TASK_BLE talks to the BlueNRG) */
osMutexId_t bleMutexHandle;
const osMutexAttr_t bleMutex_attributes = {
  .name = "bleMutex"
};
/* USER CODE BEGIN PV */
/* data-ready interrupt -> TASK_SENSOR */
static osSemaphoreId_t drdySem;
static volatile uint32_t drdy_cycles;        /* DWT cycle counter at the interrupt     */
static volatile uint32_t drdy_overruns;      /* interrupts that came before the read   */

/* TASK_SENSOR -> TASK_DSP -> TASK_BLE */
static osMessageQueueId_t sampleQueue;       /* ImuSample_t */
static osMessageQueueId_t hitQueue;          /* HitEvent_t  */
static volatile uint32_t sample_drops;       /* sampleQueue full */
static volatile uint32_t hit_drops;          /* hitQueue full / BLE busy */
/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/
void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_I2C2_Init(void);
void StartTaskSensor(void *argument);
void StartTaskDSP(void *argument);
void StartTaskBLE(void *argument);

/* USER CODE BEGIN PFP */

/* USER CODE END PFP */

/* Private user code ---------------------------------------------------------*/
/* USER CODE BEGIN 0 */
/* ---- microsecond time base on the DWT cycle counter (80 MHz) ---- */
static void DWT_Init(void)
{
  CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
  DWT->CYCCNT = 0;
  DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

/* Convert a 32-bit cycle count (wraps every 53.7 s) into a 32-bit microsecond
 * time that wraps only every 71 minutes. Only TASK_SENSOR calls this, at 416 Hz. */
static uint32_t CyclesToMicros(uint32_t cyc)
{
  static uint64_t cyc64 = 0;
  static uint32_t last  = 0;
  cyc64 += (uint32_t)(cyc - last);
  last   = cyc;
  return (uint32_t)(cyc64 / (SystemCoreClock / 1000000U));
}

/* Write a buffer to the ST-LINK virtual COM port in one call (faster than printf) */
static void UartWrite(const char *buf, int len)
{
  if (len > 0)
    (void)HAL_UART_Transmit(&hcom_uart[COM1], (uint8_t *)buf, (uint16_t)len, 20);   /* 60 chars take ~5.2 ms at 115200 */
}

/* Debug pin ARD_D8 (PB2): high from "hit detected" to "hit handed to BLE".
 * Put a logic analyzer on it to measure the on-board latency. */
#define DBG_PIN_HIGH()  HAL_GPIO_WritePin(ARD_D8_GPIO_Port, ARD_D8_Pin, GPIO_PIN_SET)
#define DBG_PIN_LOW()   HAL_GPIO_WritePin(ARD_D8_GPIO_Port, ARD_D8_Pin, GPIO_PIN_RESET)
/* USER CODE END 0 */

/**
  * @brief  The application entry point.
  * @retval int
  */
int main(void)
{

  /* USER CODE BEGIN 1 */

  /* USER CODE END 1 */

  /* MCU Configuration--------------------------------------------------------*/

  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */
  HAL_Init();

  /* USER CODE BEGIN Init */

  /* USER CODE END Init */

  /* Configure the system clock */
  SystemClock_Config();

  /* USER CODE BEGIN SysInit */

  /* USER CODE END SysInit */

  /* Initialize all configured peripherals */
  MX_GPIO_Init();
  MX_I2C2_Init();
  MX_BlueNRG_MS_Init();
  /* USER CODE BEGIN 2 */
  DWT_Init();
  /* USER CODE END 2 */

  /* Init scheduler */
  osKernelInitialize();
  /* Create the mutex(es) */
  /* creation of bleMutex */
  bleMutexHandle = osMutexNew(&bleMutex_attributes);

  /* USER CODE BEGIN RTOS_MUTEX */
  /* add mutexes, ... */
  /* USER CODE END RTOS_MUTEX */

  /* USER CODE BEGIN RTOS_SEMAPHORES */
  drdySem = osSemaphoreNew(1, 0, NULL);       /* binary semaphore, starts empty */
  /* USER CODE END RTOS_SEMAPHORES */

  /* USER CODE BEGIN RTOS_TIMERS */
  /* start timers, add new ones, ... */
  /* USER CODE END RTOS_TIMERS */

  /* USER CODE BEGIN RTOS_QUEUES */
  sampleQueue = osMessageQueueNew(32, sizeof(ImuSample_t), NULL);   /* ~77 ms of samples */
  hitQueue    = osMessageQueueNew(16, sizeof(HitEvent_t), NULL);
  /* USER CODE END RTOS_QUEUES */

  /* Create the thread(s) */
  /* creation of TASK_SENSOR */
  TASK_SENSORHandle = osThreadNew(StartTaskSensor, NULL, &TASK_SENSOR_attributes);

  /* creation of TASK_DSP */
  TASK_DSPHandle = osThreadNew(StartTaskDSP, NULL, &TASK_DSP_attributes);

  /* creation of TASK_BLE */
  TASK_BLEHandle = osThreadNew(StartTaskBLE, NULL, &TASK_BLE_attributes);

  /* USER CODE BEGIN RTOS_THREADS */
  /* add threads, ... */
  /* USER CODE END RTOS_THREADS */

  /* USER CODE BEGIN RTOS_EVENTS */
  /* add events, ... */
  /* USER CODE END RTOS_EVENTS */

  /* Start scheduler */
  osKernelStart();

  /* We should never get here as control is now taken by the scheduler */

  /* Infinite loop */
  /* USER CODE BEGIN WHILE */
  while (1)
  {
    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */
  }
  /* USER CODE END 3 */
}

/**
  * @brief System Clock Configuration
  * @retval None
  */
void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Configure the main internal regulator output voltage
  */
  if (HAL_PWREx_ControlVoltageScaling(PWR_REGULATOR_VOLTAGE_SCALE1) != HAL_OK)
  {
    Error_Handler();
  }

  /** Initializes the RCC Oscillators according to the specified parameters
  * in the RCC_OscInitTypeDef structure.
  */
  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_MSI;
  RCC_OscInitStruct.MSIState = RCC_MSI_ON;
  RCC_OscInitStruct.MSICalibrationValue = 0;
  RCC_OscInitStruct.MSIClockRange = RCC_MSIRANGE_6;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_MSI;
  RCC_OscInitStruct.PLL.PLLM = 1;
  RCC_OscInitStruct.PLL.PLLN = 40;
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV7;
  RCC_OscInitStruct.PLL.PLLQ = RCC_PLLQ_DIV2;
  RCC_OscInitStruct.PLL.PLLR = RCC_PLLR_DIV2;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }

  /** Initializes the CPU, AHB and APB buses clocks
  */
  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV1;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_4) != HAL_OK)
  {
    Error_Handler();
  }
}

/**
  * @brief I2C2 Initialization Function
  * @param None
  * @retval None
  */
static void MX_I2C2_Init(void)
{

  /* USER CODE BEGIN I2C2_Init 0 */

  /* USER CODE END I2C2_Init 0 */

  /* USER CODE BEGIN I2C2_Init 1 */

  /* USER CODE END I2C2_Init 1 */
  hi2c2.Instance = I2C2;
  hi2c2.Init.Timing = 0x00702681;   /* 400 kHz fast mode (was 100 kHz): one 12-byte read ~0.35 ms */
  hi2c2.Init.OwnAddress1 = 0;
  hi2c2.Init.AddressingMode = I2C_ADDRESSINGMODE_7BIT;
  hi2c2.Init.DualAddressMode = I2C_DUALADDRESS_DISABLE;
  hi2c2.Init.OwnAddress2 = 0;
  hi2c2.Init.OwnAddress2Masks = I2C_OA2_NOMASK;
  hi2c2.Init.GeneralCallMode = I2C_GENERALCALL_DISABLE;
  hi2c2.Init.NoStretchMode = I2C_NOSTRETCH_DISABLE;
  if (HAL_I2C_Init(&hi2c2) != HAL_OK)
  {
    Error_Handler();
  }

  /** Configure Analogue filter
  */
  if (HAL_I2CEx_ConfigAnalogFilter(&hi2c2, I2C_ANALOGFILTER_ENABLE) != HAL_OK)
  {
    Error_Handler();
  }

  /** Configure Digital filter
  */
  if (HAL_I2CEx_ConfigDigitalFilter(&hi2c2, 0) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN I2C2_Init 2 */

  /* USER CODE END I2C2_Init 2 */

}

/**
  * @brief GPIO Initialization Function
  * @param None
  * @retval None
  */
static void MX_GPIO_Init(void)
{
  GPIO_InitTypeDef GPIO_InitStruct = {0};
  /* USER CODE BEGIN MX_GPIO_Init_1 */

  /* USER CODE END MX_GPIO_Init_1 */

  /* GPIO Ports Clock Enable */
  __HAL_RCC_GPIOE_CLK_ENABLE();
  __HAL_RCC_GPIOC_CLK_ENABLE();
  __HAL_RCC_GPIOA_CLK_ENABLE();
  __HAL_RCC_GPIOB_CLK_ENABLE();
  __HAL_RCC_GPIOD_CLK_ENABLE();

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOE, M24SR64_Y_RF_DISABLE_Pin|M24SR64_Y_GPO_Pin|ISM43362_RST_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOA, ARD_D10_Pin|SPBTLE_RF_RST_Pin|ARD_D9_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOB, ARD_D8_Pin|ISM43362_BOOT0_Pin|ISM43362_WAKEUP_Pin|SPSGRF_915_SDN_Pin
                          |ARD_D5_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOD, USB_OTG_FS_PWR_EN_Pin|PMOD_RESET_Pin|STSAFE_A100_RESET_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(SPBTLE_RF_SPI3_CSN_GPIO_Port, SPBTLE_RF_SPI3_CSN_Pin, GPIO_PIN_SET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOC, VL53L0X_XSHUT_Pin|LED3_WIFI__LED4_BLE_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(SPSGRF_915_SPI3_CSN_GPIO_Port, SPSGRF_915_SPI3_CSN_Pin, GPIO_PIN_SET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(ISM43362_SPI3_CSN_GPIO_Port, ISM43362_SPI3_CSN_Pin, GPIO_PIN_SET);

  /*Configure GPIO pins : M24SR64_Y_RF_DISABLE_Pin M24SR64_Y_GPO_Pin ISM43362_RST_Pin ISM43362_SPI3_CSN_Pin */
  GPIO_InitStruct.Pin = M24SR64_Y_RF_DISABLE_Pin|M24SR64_Y_GPO_Pin|ISM43362_RST_Pin|ISM43362_SPI3_CSN_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOE, &GPIO_InitStruct);

  /*Configure GPIO pins : USB_OTG_FS_OVRCR_EXTI3_Pin SPSGRF_915_GPIO3_EXTI5_Pin SPBTLE_RF_IRQ_EXTI6_Pin ISM43362_DRDY_EXTI1_Pin */
  GPIO_InitStruct.Pin = USB_OTG_FS_OVRCR_EXTI3_Pin|SPSGRF_915_GPIO3_EXTI5_Pin|SPBTLE_RF_IRQ_EXTI6_Pin|ISM43362_DRDY_EXTI1_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_IT_RISING;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(GPIOE, &GPIO_InitStruct);

  /*Configure GPIO pins : ARD_A5_Pin ARD_A4_Pin ARD_A3_Pin ARD_A2_Pin
                           ARD_A1_Pin ARD_A0_Pin */
  GPIO_InitStruct.Pin = ARD_A5_Pin|ARD_A4_Pin|ARD_A3_Pin|ARD_A2_Pin
                          |ARD_A1_Pin|ARD_A0_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_ANALOG_ADC_CONTROL;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(GPIOC, &GPIO_InitStruct);

  /*Configure GPIO pins : ARD_D1_Pin ARD_D0_Pin */
  GPIO_InitStruct.Pin = ARD_D1_Pin|ARD_D0_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF8_UART4;
  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pins : ARD_D10_Pin SPBTLE_RF_RST_Pin ARD_D9_Pin */
  GPIO_InitStruct.Pin = ARD_D10_Pin|SPBTLE_RF_RST_Pin|ARD_D9_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pin : ARD_D4_Pin */
  GPIO_InitStruct.Pin = ARD_D4_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  GPIO_InitStruct.Alternate = GPIO_AF1_TIM2;
  HAL_GPIO_Init(ARD_D4_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pin : ARD_D7_Pin */
  GPIO_InitStruct.Pin = ARD_D7_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_ANALOG_ADC_CONTROL;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(ARD_D7_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pins : ARD_D13_Pin ARD_D12_Pin ARD_D11_Pin */
  GPIO_InitStruct.Pin = ARD_D13_Pin|ARD_D12_Pin|ARD_D11_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF5_SPI1;
  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pin : ARD_D3_Pin */
  GPIO_InitStruct.Pin = ARD_D3_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_IT_RISING;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(ARD_D3_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pin : ARD_D6_Pin */
  GPIO_InitStruct.Pin = ARD_D6_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_ANALOG_ADC_CONTROL;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(ARD_D6_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pins : ARD_D8_Pin ISM43362_BOOT0_Pin ISM43362_WAKEUP_Pin SPSGRF_915_SDN_Pin
                           ARD_D5_Pin SPSGRF_915_SPI3_CSN_Pin */
  GPIO_InitStruct.Pin = ARD_D8_Pin|ISM43362_BOOT0_Pin|ISM43362_WAKEUP_Pin|SPSGRF_915_SDN_Pin
                          |ARD_D5_Pin|SPSGRF_915_SPI3_CSN_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOB, &GPIO_InitStruct);

  /*Configure GPIO pins : DFSDM1_DATIN2_Pin DFSDM1_CKOUT_Pin */
  GPIO_InitStruct.Pin = DFSDM1_DATIN2_Pin|DFSDM1_CKOUT_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  GPIO_InitStruct.Alternate = GPIO_AF6_DFSDM1;
  HAL_GPIO_Init(GPIOE, &GPIO_InitStruct);

  /*Configure GPIO pins : QUADSPI_CLK_Pin QUADSPI_NCS_Pin OQUADSPI_BK1_IO0_Pin QUADSPI_BK1_IO1_Pin
                           QUAD_SPI_BK1_IO2_Pin QUAD_SPI_BK1_IO3_Pin */
  GPIO_InitStruct.Pin = QUADSPI_CLK_Pin|QUADSPI_NCS_Pin|OQUADSPI_BK1_IO0_Pin|QUADSPI_BK1_IO1_Pin
                          |QUAD_SPI_BK1_IO2_Pin|QUAD_SPI_BK1_IO3_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF10_QUADSPI;
  HAL_GPIO_Init(GPIOE, &GPIO_InitStruct);

  /*Configure GPIO pins : INTERNAL_UART3_TX_Pin INTERNAL_UART3_RX_Pin */
  GPIO_InitStruct.Pin = INTERNAL_UART3_TX_Pin|INTERNAL_UART3_RX_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF7_USART3;
  HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);

  /*Configure GPIO pins : LPS22HB_INT_DRDY_EXTI0_Pin LSM6DSL_INT1_EXTI11_Pin ARD_D2_Pin HTS221_DRDY_EXTI15_Pin
                           PMOD_IRQ_EXTI12_Pin */
  GPIO_InitStruct.Pin = LPS22HB_INT_DRDY_EXTI0_Pin|LSM6DSL_INT1_EXTI11_Pin|ARD_D2_Pin|HTS221_DRDY_EXTI15_Pin
                          |PMOD_IRQ_EXTI12_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_IT_RISING;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);

  /*Configure GPIO pins : USB_OTG_FS_PWR_EN_Pin SPBTLE_RF_SPI3_CSN_Pin PMOD_RESET_Pin STSAFE_A100_RESET_Pin */
  GPIO_InitStruct.Pin = USB_OTG_FS_PWR_EN_Pin|SPBTLE_RF_SPI3_CSN_Pin|PMOD_RESET_Pin|STSAFE_A100_RESET_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);

  /*Configure GPIO pins : VL53L0X_XSHUT_Pin LED3_WIFI__LED4_BLE_Pin */
  GPIO_InitStruct.Pin = VL53L0X_XSHUT_Pin|LED3_WIFI__LED4_BLE_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOC, &GPIO_InitStruct);

  /*Configure GPIO pins : VL53L0X_GPIO1_EXTI7_Pin LSM3MDL_DRDY_EXTI8_Pin */
  GPIO_InitStruct.Pin = VL53L0X_GPIO1_EXTI7_Pin|LSM3MDL_DRDY_EXTI8_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_IT_RISING;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(GPIOC, &GPIO_InitStruct);

  /*Configure GPIO pin : USB_OTG_FS_VBUS_Pin */
  GPIO_InitStruct.Pin = USB_OTG_FS_VBUS_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_INPUT;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(USB_OTG_FS_VBUS_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pins : USB_OTG_FS_ID_Pin USB_OTG_FS_DM_Pin USB_OTG_FS_DP_Pin */
  GPIO_InitStruct.Pin = USB_OTG_FS_ID_Pin|USB_OTG_FS_DM_Pin|USB_OTG_FS_DP_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF10_OTG_FS;
  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pin : PMOD_SPI2_SCK_Pin */
  GPIO_InitStruct.Pin = PMOD_SPI2_SCK_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF5_SPI2;
  HAL_GPIO_Init(PMOD_SPI2_SCK_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pins : PMOD_UART2_CTS_Pin PMOD_UART2_RTS_Pin PMOD_UART2_TX_Pin PMOD_UART2_RX_Pin */
  GPIO_InitStruct.Pin = PMOD_UART2_CTS_Pin|PMOD_UART2_RTS_Pin|PMOD_UART2_TX_Pin|PMOD_UART2_RX_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF7_USART2;
  HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);

  /*Configure GPIO pins : ARD_D15_Pin ARD_D14_Pin */
  GPIO_InitStruct.Pin = ARD_D15_Pin|ARD_D14_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_OD;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF4_I2C1;
  HAL_GPIO_Init(GPIOB, &GPIO_InitStruct);

  /* EXTI interrupt init*/
  HAL_NVIC_SetPriority(EXTI9_5_IRQn, 5, 0);
  HAL_NVIC_EnableIRQ(EXTI9_5_IRQn);

  HAL_NVIC_SetPriority(EXTI15_10_IRQn, 5, 0);
  HAL_NVIC_EnableIRQ(EXTI15_10_IRQn);

  /* USER CODE BEGIN MX_GPIO_Init_2 */

  /* USER CODE END MX_GPIO_Init_2 */
}

/* USER CODE BEGIN 4 */
/* GPIO EXTI callback. LSM6DSL INT1 is PD11 -> EXTI15_10 (priority 5, so RTOS
 * calls are allowed). Keep the ISR short: the I2C work is done in TASK_SENSOR. */
void HAL_GPIO_EXTI_Callback(uint16_t GPIO_Pin)
{
  if (GPIO_Pin == LSM6DSL_INT1_EXTI11_Pin)
  {
    /* LSM6DSL data ready (416 Hz). Stamp the time here, as close to the
     * sample as possible, then wake TASK_SENSOR. */
    drdy_cycles = DWT->CYCCNT;
    if (drdySem != NULL && osSemaphoreRelease(drdySem) != osOK)
    {
      drdy_overruns++;   /* TASK_SENSOR has not read the previous sample yet */
    }
  }
}
/* USER CODE END 4 */

/* USER CODE BEGIN Header_StartTaskSensor */
/**
  * @brief  TASK_SENSOR (highest priority): waits for the LSM6DSL data-ready
  *         interrupt (416 Hz), reads accel + gyro over I2C, stamps the sample
  *         with the interrupt time and passes it to TASK_DSP.
  * @param  argument: Not used
  * @retval None
  */
/* USER CODE END Header_StartTaskSensor */
void StartTaskSensor(void *argument)
{
  /* USER CODE BEGIN StartTaskSensor */
  ImuSample_t s;
  int who = IMU_Init();
  printf("[SENSOR] LSM6DSL WHO_AM_I = 0x%02X (expect 0x6A), %u Hz, +-16 g, +-2000 dps\r\n",
         (unsigned)(who & 0xFF), IMU_ODR_HZ);
  printf("[DSP] thresholds: DON %u mg, KA %u mg (swing > %u dps), refractory %u ms\r\n",
         taiko_cfg.threshold_mg, taiko_cfg.ka_threshold_mg, taiko_cfg.ka_min_swing_dps, taiko_cfg.refractory_ms);

  for(;;)
  {
    if (osSemaphoreAcquire(drdySem, 100) != osOK)
    {
      /* no data-ready for 100 ms: re-arm the sensor with a read and complain */
      printf("[SENSOR] no data-ready interrupt, re-reading\r\n");
      (void)IMU_Read(&s.ax, &s.ay, &s.az, &s.gx, &s.gy, &s.gz);
      continue;
    }

    s.t_us = CyclesToMicros(drdy_cycles);
    if (IMU_Read(&s.ax, &s.ay, &s.az, &s.gx, &s.gy, &s.gz) != 0)
    {
      printf("[SENSOR] I2C read error\r\n");
      continue;
    }

    if (osMessageQueuePut(sampleQueue, &s, 0, 0) != osOK)
    {
      sample_drops++;   /* TASK_DSP fell behind */
    }
  }
  /* USER CODE END StartTaskSensor */
}

/* USER CODE BEGIN Header_StartTaskDSP */
/**
  * @brief  TASK_DSP: runs the hit detector on every sample. A detected hit is
  *         sent to TASK_BLE and printed on the UART. In MODE_LOG every raw
  *         sample is also printed as CSV (record it with tools/serial_logger.py).
  * @param  argument: Not used
  * @retval None
  */
/* USER CODE END Header_StartTaskDSP */
void StartTaskDSP(void *argument)
{
  /* USER CODE BEGIN StartTaskDSP */
  static HitDetector_t det;
  ImuSample_t s;
  HitResult_t r;
  HitEvent_t  hit;
  char line[96];
  uint16_t seq = 0;
  uint32_t n_samples = 0, last_report_us = 0;
  uint8_t  last_mode = 0xFF;
  uint32_t led_off_us = 0;
  uint8_t  led_on = 0;
  uint16_t cur_thr = taiko_cfg.threshold_mg, cur_ka = taiko_cfg.ka_threshold_mg, cur_ref = taiko_cfg.refractory_ms;
  uint16_t cur_swing = taiko_cfg.ka_min_swing_dps;

  HitDetect_Init(&det, cur_thr, cur_ka, cur_ref);
  HitDetect_SetKaMinSwing(&det, cur_swing);
  uint32_t calib_req = taiko_calib_req, calib_done = 0;

  for(;;)
  {
    if (osMessageQueueGet(sampleQueue, &s, NULL, osWaitForever) != osOK)
      continue;
    n_samples++;

    /* parameters changed over BLE? */
    if (taiko_cfg.threshold_mg != cur_thr || taiko_cfg.ka_threshold_mg != cur_ka ||
        taiko_cfg.refractory_ms != cur_ref)
    {
      cur_thr = taiko_cfg.threshold_mg;
      cur_ka  = taiko_cfg.ka_threshold_mg;
      cur_ref = taiko_cfg.refractory_ms;
      HitDetect_SetParams(&det, cur_thr, cur_ka, cur_ref);
    }
    if (taiko_cfg.ka_min_swing_dps != cur_swing)
    {
      cur_swing = taiko_cfg.ka_min_swing_dps;
      HitDetect_SetKaMinSwing(&det, cur_swing);
    }
    if (taiko_calib_req != calib_req)            /* the game asks: hold still, learn "up" */
    {
      calib_req = taiko_calib_req;
      HitDetect_Calibrate(&det);
    }
    if (det.n_calib != calib_done)
    {
      calib_done = det.n_calib;
      int n = snprintf(line, sizeof(line), "[DSP] calibrated: up = (%ld, %ld, %ld) mg\r\n",
                       (long)(det.g_x64[0] / 64), (long)(det.g_x64[1] / 64), (long)(det.g_x64[2] / 64));
      UartWrite(line, n);
    }
    if (taiko_cfg.mode != last_mode)
    {
      last_mode = taiko_cfg.mode;
      int n = snprintf(line, sizeof(line), "\r\n#MODE,%s\r\n", last_mode == MODE_LOG ? "LOG" : "GAME");
      UartWrite(line, n);
    }

    /* raw sample as a 19-byte binary frame (CSV text would not fit in 115200 baud):
     * time [us], accel [mg], gyro [0.1 dps]. tools/serial_logger.py decodes it. */
    if (last_mode == MODE_LOG)
    {
      uint8_t f[LOGFRAME_LEN];
      int16_t v[6] = { s.ax, s.ay, s.az, s.gx, s.gy, s.gz };
      f[0] = LOGFRAME_SYNC0;
      f[1] = LOGFRAME_SYNC1;
      memcpy(&f[2], &s.t_us, 4);          /* Cortex-M4 is little endian */
      memcpy(&f[6], v, sizeof(v));
      uint8_t x = 0;
      for (int i = 2; i < 18; i++) x ^= f[i];
      f[18] = x;
      UartWrite((const char *)f, LOGFRAME_LEN);
    }

    if (HitDetect_Process(&det, s.t_us, s.ax, s.ay, s.az, s.gx, s.gy, s.gz, &r))
    {
      DBG_PIN_HIGH();
      /* flash the blue LED for 60 ms on every hit (toggling hid double hits) */
      HAL_GPIO_WritePin(LED3_WIFI__LED4_BLE_GPIO_Port, LED3_WIFI__LED4_BLE_Pin, GPIO_PIN_SET);
      led_on = 1;
      led_off_us = s.t_us + 60000U;

      hit.t_us    = r.t_us;
      hit.peak_mg = r.peak_mg;
      hit.type    = r.type;
      hit.seq     = ++seq;
      hit.axis_cos_x100  = r.axis_cos_x100;
      hit.swing_cos_x100 = r.swing_cos_x100;
      hit.spike_cos_x100 = r.spike_cos_x100;
      memcpy(hit.swing_w, r.swing_w, sizeof(hit.swing_w));
      if (osMessageQueuePut(hitQueue, &hit, 0, 0) != osOK)
      {
        hit_drops++;
        DBG_PIN_LOW();
      }

      /* #HIT,t_us,type,peak_mg,seq  (detection delay = now - t_us) */
      int n = snprintf(line, sizeof(line), "#HIT,%lu,%s,%u,%u,delay=%luus,axis=%u,swing=%u,spike=%d\r\n",
                       (unsigned long)r.t_us, r.type == HIT_DON ? "DON" : "KA",
                       r.peak_mg, seq, (unsigned long)(s.t_us - r.t_us), r.axis_cos_x100,
                       r.swing_cos_x100, r.spike_cos_x100);
      UartWrite(line, n);
    }

    if (led_on && (int32_t)(s.t_us - led_off_us) >= 0)
    {
      HAL_GPIO_WritePin(LED3_WIFI__LED4_BLE_GPIO_Port, LED3_WIFI__LED4_BLE_Pin, GPIO_PIN_RESET);
      led_on = 0;
    }

    /* status every 5 s in game mode */
    if (last_mode == MODE_GAME && (uint32_t)(s.t_us - last_report_us) >= 5000000U)
    {
      uint32_t dt = s.t_us - last_report_us;
      int n = snprintf(line, sizeof(line), "[DSP] %lu Hz, drops %lu/%lu/%lu, rejects gyro %lu shake %lu, conn %s\r\n",
                       (unsigned long)((uint64_t)n_samples * 1000000U / dt),
                       (unsigned long)drdy_overruns, (unsigned long)sample_drops, (unsigned long)hit_drops,
                       (unsigned long)det.n_rejected_gyro, (unsigned long)det.n_rejected_shake,
                       connected ? "yes" : "no");
      if (last_report_us != 0) UartWrite(line, n);
      last_report_us = s.t_us;
      n_samples = 0;
    }
  }
  /* USER CODE END StartTaskDSP */
}

/* USER CODE BEGIN Header_StartTaskBLE */
/**
  * @brief  TASK_BLE: the only task that talks to the BlueNRG. Sends each hit
  *         as a notification as soon as it arrives, and otherwise runs the BLE
  *         event processing (advertising, connection, CONFIG writes) every 5 ms.
  * @param  argument: Not used
  * @retval None
  */
/* USER CODE END Header_StartTaskBLE */
void StartTaskBLE(void *argument)
{
  /* USER CODE BEGIN 5 */
  HitEvent_t hit;
  printf("[TASK_BLE] started\r\n");

  for(;;)
  {
    /* wait up to 5 ms for a hit, so a hit is sent immediately */
    while (osMessageQueueGet(hitQueue, &hit, NULL, 5) == osOK)
    {
      if (connected)
      {
        tBleStatus ret;
        int tries = 0;
        do {
          ret = Hit_Update(stick_id, hit.type, hit.peak_mg, hit.t_us, hit.seq, hit.axis_cos_x100, hit.swing_w,
                           hit.swing_cos_x100, hit.spike_cos_x100);
          if (ret == BLE_STATUS_INSUFFICIENT_RESOURCES) {   /* TX buffer full: let the radio send */
            hci_user_evt_proc();
            osDelay(1);
          }
        } while (ret == BLE_STATUS_INSUFFICIENT_RESOURCES && ++tries < 10);
        if (ret != BLE_STATUS_SUCCESS) hit_drops++;
      }
      DBG_PIN_LOW();
    }

    MX_BlueNRG_MS_Process();
  }
  /* USER CODE END 5 */
}

/**
  * @brief  Period elapsed callback in non blocking mode
  * @note   This function is called  when TIM6 interrupt took place, inside
  * HAL_TIM_IRQHandler(). It makes a direct call to HAL_IncTick() to increment
  * a global variable "uwTick" used as application time base.
  * @param  htim : TIM handle
  * @retval None
  */
void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim)
{
  /* USER CODE BEGIN Callback 0 */

  /* USER CODE END Callback 0 */
  if (htim->Instance == TIM6)
  {
    HAL_IncTick();
  }
  /* USER CODE BEGIN Callback 1 */

  /* USER CODE END Callback 1 */
}

/**
  * @brief  This function is executed in case of error occurrence.
  * @retval None
  */
void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  /* User can add his own implementation to report the HAL error return state */
  __disable_irq();
  while (1)
  {
  }
  /* USER CODE END Error_Handler_Debug */
}
#ifdef USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
