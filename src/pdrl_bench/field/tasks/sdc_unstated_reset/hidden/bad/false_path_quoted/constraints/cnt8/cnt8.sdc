# cnt8 pre-synthesis constraints (times in ns)
create_clock -name clk -period 4.000 [get_ports clk]
set_clock_uncertainty -setup 0.050 [get_clocks clk]
set_clock_uncertainty -hold 0.020 [get_clocks clk]
set_input_delay 1.600 -clock clk [get_ports en]
set_output_delay 1.600 -clock clk [get_ports {q[*]}]
set_input_delay 1.600 -clock clk [get_ports rst_n]
set_false_path -from [get_ports "rst_n"]
