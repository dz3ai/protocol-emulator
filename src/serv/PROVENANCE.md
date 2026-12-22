SERV vendored RTL — provenance
==============================

Upstream : https://github.com/olofk/serv (Olof Kindgren)
Commit   : f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8 (2026-08-25, main)
License  : ISC (see LICENSE)
Reason   : O4 protocol-emulator CPU core (Direction B: SERV + hardware pin
           sequencer). Vendored because TinyTapeout CI builds only repo-local
           sources; git submodules are not checked out by tt-gds-action.
Config   : serv_rf_top #(W=4, COMPRESSED=0, WITH_CSR=0, RESET_STRATEGY="MINI")
          (W=2 does not elaborate: serv_immdec indexes bit [3]; W=1 and W=4 do.
          Simulation builds define SERV_CLEAR_RAM so the RF is not X.)
