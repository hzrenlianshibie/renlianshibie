idf_component_register(
    SRCS "main.c" "app_camera.c" "app_wifi.c" "app_upload.c" "app_trigger.c"
    INCLUDE_DIRS "."
    REQUIRES esp_http_client esp_wifi nvs_flash esp_timer esp_driver_gpio
)
