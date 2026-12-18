// Half Adder - Example Verilog Module
// Sums two 1-bit inputs, produces sum and carry outputs.

module half_adder(
    input  a,
    input  b,
    output sum,
    output cout
);
    assign sum  = a ^ b;
    assign cout = a & b;
endmodule
