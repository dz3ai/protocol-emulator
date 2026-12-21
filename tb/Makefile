# cocotb unit tests for sram_sp_wrapper against the REAL IHP behavioral SRAM
# model (PDK verilog), via iverilog. Run: make  (inside tb/)
TOPLEVEL_LANG = verilog
SIM = icarus

PDK_SRAM_VERILOG = ../../ihp-pdk-e73adb40/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/verilog

VERILOG_SOURCES = ../src/sram_sp_wrapper.v \
                  $(PDK_SRAM_VERILOG)/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
                  $(PDK_SRAM_VERILOG)/RM_IHPSG13_1P_core_behavioral_bm_bist.v

TOPLEVEL = sram_sp_wrapper
MODULE = test_sram_sp_wrapper

COMPILE_ARGS = -D FUNCTIONAL

include $(shell cocotb-config --makefiles)/Makefile.sim
