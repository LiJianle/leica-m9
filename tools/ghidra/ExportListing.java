// Ghidra headless post-script: seed entry points from vector tables, re-run analysis, and export
// a function list and a full listing.
//   analyzeHeadless <proj_dir> <proj> -import body.bin -processor M16C/60:LE:16:default \
//     -loader BinaryLoader -loader-baseAddr 0xc0000 \
//     -postScript ExportListing.java <out_prefix> [vector_table_addr[:count] ...]
// Fixed vectors of the M16C (0xfffdc..0xfffff, 4 bytes each, 20-bit address) are always seeded.
// Extra arguments name more vector tables (for example the variable vector table that INTB
// points to), each entry 4 bytes, default 64 entries.
// Output: <out_prefix>.functions.tsv (entry, end, name, size, callers, callees, strings) and
// <out_prefix>.lst (every code unit in address order, functions labelled).
//@category M9

import ghidra.app.script.GhidraScript;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.util.*;

public class ExportListing extends GhidraScript {

    private void seed(long target, String label) throws Exception {
        target &= 0xfffffL;
        Address a = toAddr(target);
        MemoryBlock b = currentProgram.getMemory().getBlock(a);
        if (b == null || !b.isInitialized()) {
            println("skip " + label + " -> " + a + " (not loaded)");
            return;
        }
        if (getInstructionAt(a) == null) {
            new DisassembleCommand(a, null, true).applyTo(currentProgram, monitor);
        }
        if (getFunctionAt(a) == null) {
            new CreateFunctionCmd(a).applyTo(currentProgram, monitor);
        }
        if (label != null && getSymbolAt(a) == null) {
            createLabel(a, label, true);
        }
    }

    private long readPtr(long addr) throws Exception {
        Memory m = currentProgram.getMemory();
        return (m.getInt(toAddr(addr)) & 0xffffffffL) & 0xfffffL;
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String out = args.length > 0 ? args[0] : "/tmp/ghidra_out";
        String[] fixed = {"undefined_insn", "overflow", "brk", "address_match", "single_step",
                          "watchdog", "dbc", "nmi", "reset"};
        for (int i = 0; i < fixed.length; i++) {
            long v = readPtr(0xfffdcL + 4 * i);
            seed(v, "vec_" + fixed[i]);
        }
        for (int k = 1; k < args.length; k++) {
            String[] p = args[k].split(":");
            long base = Long.decode(p[0]);
            int n = p.length > 1 ? Integer.decode(p[1]) : 64;
            for (int i = 0; i < n; i++) {
                long v = readPtr(base + 4 * i);
                if (v == 0xfffffL || v == 0) continue;
                seed(v, String.format("int%02d", i));
            }
        }
        analyzeChanges(currentProgram);

        Listing listing = currentProgram.getListing();
        ReferenceManager refs = currentProgram.getReferenceManager();
        try (PrintWriter f = new PrintWriter(new FileWriter(out + ".functions.tsv"))) {
            f.println("entry\tend\tname\tbytes\tcallers\tcallees\tstrings");
            for (Function fn : listing.getFunctions(true)) {
                AddressSetView body = fn.getBody();
                Set<String> strs = new LinkedHashSet<>();
                for (Address a : body.getAddresses(true)) {
                    for (Reference r : refs.getReferencesFrom(a)) {
                        Data d = getDataAt(r.getToAddress());
                        if (d != null && d.hasStringValue()) {
                            strs.add(String.valueOf(d.getValue()).replace("\t", " ").replace("\n", "\\n"));
                        }
                    }
                }
                f.printf("%s\t%s\t%s\t%d\t%d\t%d\t%s%n", fn.getEntryPoint(), body.getMaxAddress(), fn.getName(),
                         body.getNumAddresses(), fn.getCallingFunctions(monitor).size(),
                         fn.getCalledFunctions(monitor).size(), String.join(" | ", strs));
            }
        }
        try (PrintWriter f = new PrintWriter(new FileWriter(out + ".lst"))) {
            CodeUnitIterator it = listing.getCodeUnits(true);
            while (it.hasNext()) {
                CodeUnit cu = it.next();
                Function fn = getFunctionAt(cu.getAddress());
                if (fn != null) {
                    f.println();
                    f.println(fn.getName() + ":");
                }
                if (cu instanceof Instruction) {
                    StringBuilder bytes = new StringBuilder();
                    for (byte b : cu.getBytes()) bytes.append(String.format("%02x ", b & 0xff));
                    f.printf("%s:\t%-18s\t%s%n", cu.getAddress(), bytes.toString().trim(), cu.toString());
                } else if (cu instanceof Data && ((Data) cu).isDefined()) {
                    f.printf("%s:\tdata\t%s%n", cu.getAddress(), cu.toString());
                }
            }
        }
        println("exported to " + out);
    }
}
