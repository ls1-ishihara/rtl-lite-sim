# 自動生成: ブロック/エッジ表（run_trial.py）

### picosoc_level1（picosoc）

| ブロック | 種別 | 根拠（ファイル:行） | 文/ポート数 |
|---|---|---|---|
| iomem ユーザ回路I/F（出力） | 出力ポート群 | iomem_addr, iomem_valid, iomem_wdata, iomem_wstrb | 4 |
| iomem ユーザ回路I/F（入力） | 入力ポート群 | iomem_rdata, iomem_ready | 2 |
| 外部割込み（入力） | 入力ポート群 | irq_[5-7] | 3 |
| シリアル端子（出力） | 出力ポート群 | ser_tx | 1 |
| シリアル端子（入力） | 入力ポート群 | ser_rx | 1 |
| SPI Flash 端子（出力） | 出力ポート群 | flash_clk, flash_csb, flash_io[0-3]_do, flash_io[0-3]_oe | 10 |
| SPI Flash 端子（入力） | 入力ポート群 | flash_io[0-3]_di | 4 |
| PicoRV32 CPU | インスタンス | third_party/picorv32/picosoc/picosoc.v:134 | 27 |
| XIP SPI Flash コントローラ | インスタンス | third_party/picorv32/picosoc/picosoc.v:159 | 23 |
| UART | インスタンス | third_party/picorv32/picosoc/picosoc.v:190 | 12 |
| オンチップ SRAM | インスタンス | third_party/picorv32/picosoc/picosoc.v:211 | 5 |
| IRQ ベクタ組立 | グルー論理 | picosoc.v:86–89 | 3 |
| システムバス制御 | グルー論理 | picosoc.v:112–215 | 16 |

| # | 接続（書く側 → 読む側） | bit | 信号 | 書く側の根拠 | 読む側の根拠 |
|---|---|---|---|---|---|
| 1 | iomem ユーザ回路I/F（入力） → システムバス制御 | 33 | iomem_rdata, iomem_ready | port iomem_rdata, port iomem_ready | picosoc.v:127, picosoc.v:130 |
| 2 | 外部割込み（入力） → IRQ ベクタ組立 | 3 | irq_[5-7] | port irq_5, port irq_6, port irq_7 | picosoc.v:89 |
| 3 | SPI Flash 端子（入力） → XIP SPI Flash コントローラ | 4 | flash_io[0-3]_di | port flash_io0_di, port flash_io1_di, port flash_io2_di, port flash_io3_di | spimemio.flash_io0_di (picosoc.v:159), spimemio.flash_io1_di (picosoc.v:159), spimemio.flash_io2_di (picosoc.v:159), spimemio.flash_io3_di (picosoc.v:159) |
| 4 | シリアル端子（入力） → UART | 1 | ser_rx | port ser_rx | simpleuart.ser_rx (picosoc.v:190) |
| 5 | IRQ ベクタ組立 → PicoRV32 CPU | 32 | irq | picosoc.v:89 | cpu.irq (picosoc.v:134) |
| 6 | PicoRV32 CPU → オンチップ SRAM | 64 | mem_addr, mem_wdata | cpu.mem_addr (picosoc.v:134), cpu.mem_wdata (picosoc.v:134) | memory.addr (picosoc.v:211), memory.wdata (picosoc.v:211) |
| 7 | PicoRV32 CPU → システムバス制御 | 69 | mem_addr, mem_valid, mem_wdata, mem_wstrb | cpu.mem_addr (picosoc.v:134), cpu.mem_valid (picosoc.v:134), cpu.mem_wdata (picosoc.v:134), cpu.mem_wstrb (picosoc.v:134) | conn:memory.wen, conn:simpleuart.reg_dat_re, conn:simpleuart.reg_dat_we, conn:simpleuart.reg_div_we, conn:spimemio.cfgreg_we, conn:spimemio.valid …他8 |
| 8 | PicoRV32 CPU → XIP SPI Flash コントローラ | 64 | mem_addr, mem_wdata | cpu.mem_addr (picosoc.v:134), cpu.mem_wdata (picosoc.v:134) | spimemio.addr (picosoc.v:159), spimemio.cfgreg_di (picosoc.v:159) |
| 9 | PicoRV32 CPU → UART | 32 | mem_wdata | cpu.mem_wdata (picosoc.v:134) | simpleuart.reg_dat_di (picosoc.v:190), simpleuart.reg_div_di (picosoc.v:190) |
| 10 | システムバス制御 → オンチップ SRAM | 4 | wen(接続式) | conn:memory.wen | memory.wen (picosoc.v:211) |
| 11 | システムバス制御 → iomem ユーザ回路I/F（出力） | 69 | iomem_addr, iomem_valid, iomem_wdata, iomem_wstrb | picosoc.v:112, picosoc.v:113, picosoc.v:114, picosoc.v:115 | port iomem_addr, port iomem_valid, port iomem_wdata, port iomem_wstrb |
| 12 | システムバス制御 →（戻り） PicoRV32 CPU | 33 | mem_rdata, mem_ready | picosoc.v:127, picosoc.v:130 | cpu.mem_rdata (picosoc.v:134), cpu.mem_ready (picosoc.v:134) |
| 13 | システムバス制御 → XIP SPI Flash コントローラ | 5 | cfgreg_we(接続式), valid(接続式) | conn:spimemio.cfgreg_we, conn:spimemio.valid | spimemio.cfgreg_we (picosoc.v:159), spimemio.valid (picosoc.v:159) |
| 14 | システムバス制御 → UART | 6 | reg_dat_re(接続式), reg_dat_we(接続式), reg_div_we(接続式) | conn:simpleuart.reg_dat_re, conn:simpleuart.reg_dat_we, conn:simpleuart.reg_div_we | simpleuart.reg_dat_re (picosoc.v:190), simpleuart.reg_dat_we (picosoc.v:190), simpleuart.reg_div_we (picosoc.v:190) |
| 15 | オンチップ SRAM →（戻り） システムバス制御 | 32 | ram_rdata | memory.rdata (picosoc.v:211) | picosoc.v:130 |
| 16 | XIP SPI Flash コントローラ →（戻り） システムバス制御 | 65 | spimem_rdata, spimem_ready, spimemio_cfgreg_do | spimemio.cfgreg_do (picosoc.v:159), spimemio.rdata (picosoc.v:159), spimemio.ready (picosoc.v:159) | picosoc.v:127, picosoc.v:130 |
| 17 | XIP SPI Flash コントローラ → SPI Flash 端子（出力） | 10 | flash_clk, flash_csb, flash_io[0-3]_do, flash_io[0-3]_oe | spimemio.flash_clk (picosoc.v:159), spimemio.flash_csb (picosoc.v:159), spimemio.flash_io0_do (picosoc.v:159), spimemio.flash_io0_oe (picosoc.v:159), spimemio.flash_io1_do (picosoc.v:159), spimemio.flash_io1_oe (picosoc.v:159) …他4 | port flash_clk, port flash_csb, port flash_io0_do, port flash_io0_oe, port flash_io1_do, port flash_io1_oe …他4 |
| 18 | UART →（戻り） システムバス制御 | 65 | simpleuart_reg_dat_do, simpleuart_reg_dat_wait, simpleuart_reg_div_do | simpleuart.reg_dat_do (picosoc.v:190), simpleuart.reg_dat_wait (picosoc.v:190), simpleuart.reg_div_do (picosoc.v:190) | picosoc.v:127, picosoc.v:130 |
| 19 | UART → シリアル端子（出力） | 1 | ser_tx | simpleuart.ser_tx (picosoc.v:190) | port ser_tx |

- 書込み無しで除外した文: なし
- 誰にも読まれない値のみを作る文（デバッグ用など）として除外: なし
- 書かれるが読まれない信号: mem_instr
- 読まれるが駆動元の無い信号: なし
- 未接続のインスタンスポート: cpu: eoi, mem_la_*(5), pcpi_*(7), trace_data, trace_valid, trap
- 接続が無く図から外したブロック: なし

### picorv32_core_picosoc_cfg（picosoc.cpu）

| ブロック | 種別 | 根拠（ファイル:行） | 文/ポート数 |
|---|---|---|---|
| トラップ（出力） | 出力ポート群 | trap | 1 |
| メモリI/F（出力） | 出力ポート群 | mem_addr, mem_instr, mem_valid, mem_wdata, mem_wstrb | 5 |
| メモリI/F（入力） | 入力ポート群 | mem_rdata, mem_ready | 2 |
| 先読みメモリI/F（出力） | 出力ポート群 | mem_la_addr, mem_la_read, mem_la_wdata, mem_la_write, mem_la_wstrb | 5 |
| PCPI（出力） | 出力ポート群 | pcpi_insn, pcpi_rs[1-2], pcpi_valid | 4 |
| PCPI（入力） | 入力ポート群 | pcpi_rd, pcpi_ready, pcpi_wait, pcpi_wr | 4 |
| 割込み（入力） | 入力ポート群 | irq | 1 |
| 割込み（出力） | 出力ポート群 | eoi | 1 |
| トレース（出力） | 出力ポート群 | trace_data, trace_valid | 2 |
| 乗算器（PCPI） | インスタンス | third_party/picorv32/picorv32.v:286 | 10 |
| 除算器（PCPI） | インスタンス | third_party/picorv32/picorv32.v:306 | 10 |
| レジスタファイル | インスタンス | third_party/picorv32/picorv32.v:1376 | 8 |
| 冒頭部（最初の節見出しより前） | 節/規則 | picorv32.v:191–192 | 2 |
| Internal PCPI Cores | 節/規則 | picorv32.v:325–325 | 1 |
| Memory Interface | 節/規則 | picorv32.v:362–565 | 14 |
| Instruction Decoder | 節/規則 | picorv32.v:679–858 | 6 |
| Main State Machine | 節/規則 | picorv32.v:1213–1402 | 5 |
| ALU | 節/規則 | picorv32.v:1239–1249 | 2 |
| Register File I/F | 節/規則 | picorv32.v:1309–1387 | 6 |

| # | 接続（書く側 → 読む側） | bit | 信号 | 書く側の根拠 | 読む側の根拠 |
|---|---|---|---|---|---|
| 1 | メモリI/F（入力） → Memory Interface | 33 | mem_rdata, mem_ready | port mem_rdata, port mem_ready | picorv32.v:373, picorv32.v:384, picorv32.v:390, picorv32.v:401, picorv32.v:430, picorv32.v:565 |
| 2 | 割込み（入力） → Main State Machine | 32 | irq | port irq | picorv32.v:1402 |
| 3 | PCPI（入力） → Internal PCPI Cores | 35 | pcpi_rd, pcpi_ready, pcpi_wait, pcpi_wr | port pcpi_rd, port pcpi_ready, port pcpi_wait, port pcpi_wr | picorv32.v:325 |
| 4 | Memory Interface → メモリI/F（出力） | 70 | mem_addr, mem_instr, mem_valid, mem_wdata, mem_wstrb | picorv32.v:565 | port mem_addr, port mem_instr, port mem_valid, port mem_wdata, port mem_wstrb |
| 5 | Memory Interface → 先読みメモリI/F（出力） | 70 | mem_la_addr, mem_la_read, mem_la_wdata, mem_la_write, mem_la_wstrb | picorv32.v:379, picorv32.v:380, picorv32.v:382, picorv32.v:401 | port mem_la_addr, port mem_la_read, port mem_la_wdata, port mem_la_write, port mem_la_wstrb |
| 6 | Memory Interface → Main State Machine | 34 | mem_done, mem_rdata_word, prefetched_high_word | picorv32.v:376, picorv32.v:401, picorv32.v:565 | picorv32.v:1295, picorv32.v:1402 |
| 7 | Memory Interface → Instruction Decoder | 97 | mem_done, mem_rdata_latched, mem_rdata_q, next_insn_opcode | picorv32.v:376, picorv32.v:386, picorv32.v:430 | picorv32.v:778, picorv32.v:809, picorv32.v:858 |
| 8 | Instruction Decoder → PCPI（出力） | 32 | pcpi_insn | picorv32.v:858 | port pcpi_insn |
| 9 | Instruction Decoder → ALU | 21 | instr_*(17), is_*(4) | picorv32.v:858 | picorv32.v:1239, picorv32.v:1249 |
| 10 | Instruction Decoder → Register File I/F | 10 | decoded_rs[1-2] | picorv32.v:858 | picorv32.v:1373, picorv32.v:1374, picorv32.v:1387 |
| 11 | Instruction Decoder → Main State Machine | 113 | compressed_instr, decoded_*(4), instr_*(29), is_*(9) | picorv32.v:679, picorv32.v:688, picorv32.v:858 | picorv32.v:1402 |
| 12 | Instruction Decoder → 除算器（PCPI） | 32 | pcpi_insn | picorv32.v:858 | pcpi_div.pcpi_insn (picorv32.v:306) |
| 13 | Instruction Decoder → 乗算器（PCPI） | 32 | pcpi_insn | picorv32.v:858 | pcpi_mul.pcpi_insn (picorv32.v:286) |
| 14 | Register File I/F → レジスタファイル | 51 | cpuregs_raddr[1-2], cpuregs_waddr, cpuregs_wrdata, wen(接続式) | conn:cpuregs.wen, picorv32.v:1309, picorv32.v:1372, picorv32.v:1373, picorv32.v:1374 | cpuregs.raddr1 (picorv32.v:1376), cpuregs.raddr2 (picorv32.v:1376), cpuregs.waddr (picorv32.v:1376), cpuregs.wdata (picorv32.v:1376), cpuregs.wen (picorv32.v:1376) |
| 15 | Register File I/F → Main State Machine | 64 | cpuregs_rs[1-2] | picorv32.v:1387 | picorv32.v:1402 |
| 16 | レジスタファイル →（戻り） Register File I/F | 64 | cpuregs_rdata[1-2] | cpuregs.rdata1 (picorv32.v:1376), cpuregs.rdata2 (picorv32.v:1376) | picorv32.v:1387 |
| 17 | Main State Machine → ALU | 64 | reg_op[1-2] | picorv32.v:1402 | picorv32.v:1239, picorv32.v:1249 |
| 18 | Main State Machine → 割込み（出力） | 32 | eoi | picorv32.v:1402 | port eoi |
| 19 | Main State Machine → PCPI（出力） | 1 | pcpi_valid | picorv32.v:1402 | port pcpi_valid |
| 20 | Main State Machine →（戻り） Register File I/F | 211 | alu_out_q, cpu_state, irq_mask, irq_pending, irq_state, latched_branch, latched_compr, latched_rd, latched_stalu, latched_store, reg_next_pc, reg_out, reg_pc | picorv32.v:1402 | conn:cpuregs.wen, picorv32.v:1309, picorv32.v:1372, picorv32.v:1387 |
| 21 | Main State Machine → トレース（出力） | 37 | trace_data, trace_valid | picorv32.v:1402 | port trace_data, port trace_valid |
| 22 | Main State Machine → トラップ（出力） | 1 | trap | picorv32.v:1402 | port trap |
| 23 | Main State Machine →（戻り） Instruction Decoder | 39 | decoder_pseudo_trigger, decoder_pseudo_trigger_q, decoder_trigger, decoder_trigger_q, launch_next_insn, mem_do_rinst, next_pc, trap | picorv32.v:1213, picorv32.v:1400, picorv32.v:1402 | picorv32.v:778, picorv32.v:809, picorv32.v:858 |
| 24 | Main State Machine → 冒頭部（最初の節見出しより前） | 64 | reg_op[1-2] | picorv32.v:1402 | picorv32.v:191, picorv32.v:192 |
| 25 | Main State Machine → 除算器（PCPI） | 1 | pcpi_valid | picorv32.v:1402 | pcpi_div.pcpi_valid (picorv32.v:306) |
| 26 | Main State Machine →（戻り） Memory Interface | 104 | clear_prefetched_high_word, mem_do_prefetch, mem_do_rdata, mem_do_rinst, mem_do_wdata, mem_wordsize, next_pc, reg_op[1-2], trap | picorv32.v:1213, picorv32.v:1295, picorv32.v:1402 | picorv32.v:362, picorv32.v:372, picorv32.v:373, picorv32.v:376, picorv32.v:379, picorv32.v:380 …他4 |
| 27 | Main State Machine → 乗算器（PCPI） | 1 | pcpi_valid | picorv32.v:1402 | pcpi_mul.pcpi_valid (picorv32.v:286) |
| 28 | ALU →（戻り） Main State Machine | 33 | alu_out, alu_out_0 | picorv32.v:1249 | picorv32.v:1402 |
| 29 | 冒頭部（最初の節見出しより前） → PCPI（出力） | 64 | pcpi_rs[1-2] | picorv32.v:191, picorv32.v:192 | port pcpi_rs1, port pcpi_rs2 |
| 30 | 冒頭部（最初の節見出しより前） → 除算器（PCPI） | 64 | pcpi_rs[1-2] | picorv32.v:191, picorv32.v:192 | pcpi_div.pcpi_rs1 (picorv32.v:306), pcpi_div.pcpi_rs2 (picorv32.v:306) |
| 31 | 冒頭部（最初の節見出しより前） → 乗算器（PCPI） | 64 | pcpi_rs[1-2] | picorv32.v:191, picorv32.v:192 | pcpi_mul.pcpi_rs1 (picorv32.v:286), pcpi_mul.pcpi_rs2 (picorv32.v:286) |
| 32 | 除算器（PCPI） → Internal PCPI Cores | 35 | pcpi_div_rd, pcpi_div_ready, pcpi_div_wait, pcpi_div_wr | pcpi_div.pcpi_rd (picorv32.v:306), pcpi_div.pcpi_ready (picorv32.v:306), pcpi_div.pcpi_wait (picorv32.v:306), pcpi_div.pcpi_wr (picorv32.v:306) | picorv32.v:325 |
| 33 | 乗算器（PCPI） → Internal PCPI Cores | 35 | pcpi_mul_rd, pcpi_mul_ready, pcpi_mul_wait, pcpi_mul_wr | pcpi_mul.pcpi_rd (picorv32.v:286), pcpi_mul.pcpi_ready (picorv32.v:286), pcpi_mul.pcpi_wait (picorv32.v:286), pcpi_mul.pcpi_wr (picorv32.v:286) | picorv32.v:325 |
| 34 | Internal PCPI Cores →（戻り） Main State Machine | 35 | pcpi_int_rd, pcpi_int_ready, pcpi_int_wait, pcpi_int_wr | picorv32.v:325 | picorv32.v:1402 |

- 書込み無しで除外した文: picorv32.v:546
- 誰にも読まれない値のみを作る文（デバッグ用など）として除外: picorv32.v:183, picorv32.v:184, picorv32.v:185, picorv32.v:186, picorv32.v:187, picorv32.v:188, picorv32.v:189, picorv32.v:375, picorv32.v:1186
- 書かれるが読まれない信号: dbg_insn_addr, dbg_rs1val, dbg_rs1val_valid, dbg_rs2val, dbg_rs2val_valid, dbg_valid_insn
- 読まれるが駆動元の無い信号: なし
- 未接続のインスタンスポート: なし
- 接続が無く図から外したブロック: なし

### picorv32_core_default（picorv32）

| ブロック | 種別 | 根拠（ファイル:行） | 文/ポート数 |
|---|---|---|---|
| トラップ（出力） | 出力ポート群 | trap | 1 |
| メモリI/F（出力） | 出力ポート群 | mem_addr, mem_instr, mem_valid, mem_wdata, mem_wstrb | 5 |
| メモリI/F（入力） | 入力ポート群 | mem_rdata, mem_ready | 2 |
| 先読みメモリI/F（出力） | 出力ポート群 | mem_la_addr, mem_la_read, mem_la_wdata, mem_la_write, mem_la_wstrb | 5 |
| PCPI（出力） | 出力ポート群 | pcpi_insn, pcpi_rs[1-2], pcpi_valid | 4 |
| PCPI（入力） | 入力ポート群 | pcpi_rd, pcpi_ready, pcpi_wait, pcpi_wr | 4 |
| 割込み（入力） | 入力ポート群 | irq | 1 |
| 割込み（出力） | 出力ポート群 | eoi | 1 |
| トレース（出力） | 出力ポート群 | trace_data, trace_valid | 2 |
| 冒頭部（最初の節見出しより前） | 節/規則 | picorv32.v:191–192 | 2 |
| Internal PCPI Cores | 節/規則 | picorv32.v:299–325 | 9 |
| Memory Interface | 節/規則 | picorv32.v:362–565 | 14 |
| Instruction Decoder | 節/規則 | picorv32.v:679–858 | 6 |
| Main State Machine | 節/規則 | picorv32.v:1213–1402 | 5 |
| ALU | 節/規則 | picorv32.v:1239–1249 | 2 |
| Register File I/F | 節/規則 | picorv32.v:1309–1348 | 3 |

| # | 接続（書く側 → 読む側） | bit | 信号 | 書く側の根拠 | 読む側の根拠 |
|---|---|---|---|---|---|
| 1 | メモリI/F（入力） → Memory Interface | 33 | mem_rdata, mem_ready | port mem_rdata, port mem_ready | picorv32.v:373, picorv32.v:384, picorv32.v:390, picorv32.v:401, picorv32.v:430, picorv32.v:565 |
| 2 | PCPI（入力） → Internal PCPI Cores | 35 | pcpi_rd, pcpi_ready, pcpi_wait, pcpi_wr | port pcpi_rd, port pcpi_ready, port pcpi_wait, port pcpi_wr | picorv32.v:325 |
| 3 | 割込み（入力） → Main State Machine | 32 | irq | port irq | picorv32.v:1402 |
| 4 | Memory Interface → メモリI/F（出力） | 70 | mem_addr, mem_instr, mem_valid, mem_wdata, mem_wstrb | picorv32.v:565 | port mem_addr, port mem_instr, port mem_valid, port mem_wdata, port mem_wstrb |
| 5 | Memory Interface → 先読みメモリI/F（出力） | 70 | mem_la_addr, mem_la_read, mem_la_wdata, mem_la_write, mem_la_wstrb | picorv32.v:379, picorv32.v:380, picorv32.v:382, picorv32.v:401 | port mem_la_addr, port mem_la_read, port mem_la_wdata, port mem_la_write, port mem_la_wstrb |
| 6 | Memory Interface → Main State Machine | 34 | mem_done, mem_rdata_word, prefetched_high_word | picorv32.v:376, picorv32.v:401, picorv32.v:565 | picorv32.v:1295, picorv32.v:1402 |
| 7 | Memory Interface → Instruction Decoder | 97 | mem_done, mem_rdata_latched, mem_rdata_q, next_insn_opcode | picorv32.v:376, picorv32.v:386, picorv32.v:430 | picorv32.v:778, picorv32.v:809, picorv32.v:858 |
| 8 | Instruction Decoder → PCPI（出力） | 32 | pcpi_insn | picorv32.v:858 | port pcpi_insn |
| 9 | Instruction Decoder → ALU | 21 | instr_*(17), is_*(4) | picorv32.v:858 | picorv32.v:1239, picorv32.v:1249 |
| 10 | Instruction Decoder → Main State Machine | 113 | compressed_instr, decoded_*(4), instr_*(29), is_*(9) | picorv32.v:679, picorv32.v:688, picorv32.v:858 | picorv32.v:1402 |
| 11 | Instruction Decoder → Register File I/F | 10 | decoded_rs[1-2] | picorv32.v:858 | picorv32.v:1348 |
| 12 | Register File I/F → Main State Machine | 64 | cpuregs_rs[1-2] | picorv32.v:1348 | picorv32.v:1402 |
| 13 | Internal PCPI Cores → Main State Machine | 35 | pcpi_int_rd, pcpi_int_ready, pcpi_int_wait, pcpi_int_wr | picorv32.v:325 | picorv32.v:1402 |
| 14 | Main State Machine → ALU | 64 | reg_op[1-2] | picorv32.v:1402 | picorv32.v:1239, picorv32.v:1249 |
| 15 | Main State Machine → 割込み（出力） | 32 | eoi | picorv32.v:1402 | port eoi |
| 16 | Main State Machine →（戻り） Register File I/F | 211 | alu_out_q, cpu_state, irq_mask, irq_pending, irq_state, latched_branch, latched_compr, latched_rd, latched_stalu, latched_store, reg_next_pc, reg_out, reg_pc | picorv32.v:1402 | picorv32.v:1309, picorv32.v:1337, picorv32.v:1348 |
| 17 | Main State Machine → PCPI（出力） | 1 | pcpi_valid | picorv32.v:1402 | port pcpi_valid |
| 18 | Main State Machine →（戻り） Instruction Decoder | 39 | decoder_pseudo_trigger, decoder_pseudo_trigger_q, decoder_trigger, decoder_trigger_q, launch_next_insn, mem_do_rinst, next_pc, trap | picorv32.v:1213, picorv32.v:1400, picorv32.v:1402 | picorv32.v:778, picorv32.v:809, picorv32.v:858 |
| 19 | Main State Machine → 冒頭部（最初の節見出しより前） | 64 | reg_op[1-2] | picorv32.v:1402 | picorv32.v:191, picorv32.v:192 |
| 20 | Main State Machine →（戻り） Memory Interface | 104 | clear_prefetched_high_word, mem_do_prefetch, mem_do_rdata, mem_do_rinst, mem_do_wdata, mem_wordsize, next_pc, reg_op[1-2], trap | picorv32.v:1213, picorv32.v:1295, picorv32.v:1402 | picorv32.v:362, picorv32.v:372, picorv32.v:373, picorv32.v:376, picorv32.v:379, picorv32.v:380 …他4 |
| 21 | Main State Machine → トレース（出力） | 37 | trace_data, trace_valid | picorv32.v:1402 | port trace_data, port trace_valid |
| 22 | Main State Machine → トラップ（出力） | 1 | trap | picorv32.v:1402 | port trap |
| 23 | ALU →（戻り） Main State Machine | 33 | alu_out, alu_out_0 | picorv32.v:1249 | picorv32.v:1402 |
| 24 | 冒頭部（最初の節見出しより前） → PCPI（出力） | 64 | pcpi_rs[1-2] | picorv32.v:191, picorv32.v:192 | port pcpi_rs1, port pcpi_rs2 |

- 書込み無しで除外した文: picorv32.v:546
- 誰にも読まれない値のみを作る文（デバッグ用など）として除外: picorv32.v:183, picorv32.v:184, picorv32.v:185, picorv32.v:186, picorv32.v:187, picorv32.v:188, picorv32.v:189, picorv32.v:375, picorv32.v:1186
- 書かれるが読まれない信号: dbg_insn_addr, dbg_rs1val, dbg_rs1val_valid, dbg_rs2val, dbg_rs2val_valid, dbg_valid_insn
- 読まれるが駆動元の無い信号: なし
- 未接続のインスタンスポート: なし
- 接続が無く図から外したブロック: なし
