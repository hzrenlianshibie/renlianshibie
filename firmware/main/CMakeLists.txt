idf_component_register(
    SRCS "main.c" "app_camera.c" "app_wifi.c" "app_upload.c" "app_trigger.c" "app_display.c" "app_queue.c" "app_config.c" "app_setup.c"
    INCLUDE_DIRS "."
    REQUIRES esp_http_client esp_wifi nvs_flash esp_timer esp_driver_gpio spi_flash esp_psram mbedtls esp_http_server
)
