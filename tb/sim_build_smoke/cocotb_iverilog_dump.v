module cocotb_iverilog_dump();
initial begin
    $dumpfile("sim_build_smoke/serv_smoke_top.fst");
    $dumpvars(0, serv_smoke_top);
end
endmodule
