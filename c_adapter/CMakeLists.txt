cmake_minimum_required(VERSION 3.16)
project(wirecontract_c_adapter C)

set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

function(add_wc_warnings target_name)
    if(MSVC)
        target_compile_options(${target_name} PRIVATE /W4 /WX)
    else()
        target_compile_options(${target_name} PRIVATE -Wall -Wextra -Wpedantic -Werror)
    endif()
endfunction()

add_executable(wc_device
    protocol.c
    device.c
    main.c
)
add_wc_warnings(wc_device)

add_executable(wc_device_no_dedup
    protocol.c
    device.c
    main.c
)
target_compile_definitions(wc_device_no_dedup PRIVATE WC_DISABLE_DEDUP=1)
add_wc_warnings(wc_device_no_dedup)
