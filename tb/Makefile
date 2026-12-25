# cocotb unit tests for sram_sp_wrapper against the REAL IHP behavioral SRAM
# model (PDK verilog), via iverilog. Run: make  (inside tb/)
TOPLEVEL_LANG = verilog
SIM = icarus

# SRAM models: vendored copy of the PDK verilog models (macros/)
PDK_SRAM_VERILOG = ../macros
STDCELL_VERILOG = ../macros/sg13cmos5l_stdcell.v

VERILOG_SOURCES = ../src/sram_sp_wrapper.v \
                  ../macros/sg13cmos5l_stdcell.v \
                  $(PDK_SRAM_VERILOG)/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
                  $(PDK_SRAM_VERILOG)/RM_IHPSG13_1P_core_behavioral_bm_bist.v

TOPLEVEL = sram_sp_wrapper
MODULE = test_sram_sp_wrapper

COMPILE_ARGS = -D FUNCTIONAL

include $(shell cocotb-config --makefiles)/Makefile.sim
