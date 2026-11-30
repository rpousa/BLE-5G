cmake_minimum_required(VERSION 3.22.0)

include(${SdkRootDirPath}/cmake/extension/mcux.cmake)

project(ubx_probe LANGUAGES C CXX ASM PROJECT_BOARD_PORT_PATH ${board_root}/${board}/demo_apps/hello_world)

include(${SdkRootDirPath}/CMakeLists.txt)

if(NOT DEFINED UBX_REV)
  set(UBX_REV B)
endif()
mcux_add_macro(CC "-DOM_UBX100_001_REV_${UBX_REV}=1")

mcux_add_source(
    BASE_PATH ${SdkRootDirPath}
    SOURCES examples/demo_apps/ubx_probe/ubx_probe.c
    examples/demo_apps/ubx_probe/hrml/fsci/src/phscaFsci.c
    examples/demo_apps/ubx_probe/hrml/hal/src/phscaGpio.c
    examples/demo_apps/ubx_probe/hrml/hal/src/phscaIrq.c
    examples/demo_apps/ubx_probe/hrml/hal/src/phscaSpi.c
    examples/demo_apps/ubx_probe/hrml/hal/src/phscaTimer.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaMcu.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaRadioModemCommon.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaRadioModemFlashLoader.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaRadioModemTest.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaRadioModemUtils.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaRadioModemWisun.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaRadioModemWmbus.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaTransport.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaUtilsAssert.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaUtilsHostSoftwareVersion.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaUtilsMapErrorCode.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaUtilsParseStatusCode.c
    examples/demo_apps/ubx_probe/hrml/interface/src/phscaUtilsSafeMem.c
    drivers/lpflexcomm/lpspi/fsl_lpspi.c
    drivers/ctimer/fsl_ctimer.c
)
mcux_add_include(
    BASE_PATH ${SdkRootDirPath}
    INCLUDES examples/demo_apps/ubx_probe/hrml/interface/inc
             examples/demo_apps/ubx_probe/hrml/fsci/inc
             examples/demo_apps/ubx_probe/hrml/hal/inc
             examples/demo_apps/ubx_probe/hrml/hal/src
             drivers/lpflexcomm/lpspi
             drivers/ctimer
)

include(${SdkRootDirPath}/${board_root}/${board}/demo_apps/hello_world/reconfig.cmake OPTIONAL)

mcux_convert_binary(BINARY ${APPLICATION_BINARY_DIR}/${MCUX_SDK_PROJECT_NAME}.bin)
