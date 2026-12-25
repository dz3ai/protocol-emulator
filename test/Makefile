# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
# SRAM macro simulation models (vendored copy of the PDK's, see macros/);
# needed by BOTH the RTL and the gate-level simulation
SRAM_MODELS = $(SRC_DIR)/../macros/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
              $(SRC_DIR)/../macros/RM_IHPSG13_1P_1024x32_c2_bm_bist.v
PROJECT_SOURCES = tt_um_dz3ai_protocol_emulator.v protocol_emulator.v loader.v uart_rx.v serv_bus.v seq_mmio.v sequencer.v sram_sp_wrapper.v serv/serv_aligner.v serv/serv_alu.v serv/serv_bufreg.v serv/serv_bufreg2.v serv/serv_compdec.v serv/serv_csr.v serv/serv_ctrl.v serv/serv_debug.v serv/serv_decode.v serv/serv_immdec.v serv/serv_mem_if.v serv/serv_rf_if.v serv/serv_rf_ram.v serv/serv_rf_ram_if.v serv/serv_rf_top.v serv/serv_state.v serv/serv_synth_wrapper.v serv/serv_top.v serv/servile_arbiter.v

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
VERILOG_SOURCES += $(SRAM_MODELS)
VERILOG_SOURCES += $(SRC_DIR)/../macros/sg13cmos5l_stdcell.v
COMPILE_ARGS    += -DFUNCTIONAL

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v)
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v
# the SRAM models are the vendored ones defined above (no PDK copy needed)
VERILOG_SOURCES += $(SRAM_MODELS)

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim
