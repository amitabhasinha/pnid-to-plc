# Control description (DRAFT)

Written from the P&ID drawings alone. Setpoints, sequences, interlock logic and alarm limits are not on a P&ID: complete them with the process engineer.

## R2.pdf, page 1

### RAW WATER POND (basin)

### RUTTAN LAKE (basin) EL 284.49 MASL MAX / 245.0 MIN

### BREHAUT LAKE (basin) (FUTURE)

### RUTTAN OPEN PIT (basin) EL 280.0 MASL MAX / 245.0 MIN

### PU-3 (pump) 100 GPM 20 PSI
- HS P3: Hand switch

### PU-4 (pump) 100 GPM 20 PSI
- HS P4: Hand switch

### PU-1 (pump)
- SC 1: Speed controller
- YSX 1A: Event / state sx
- YSX 1B: Event / state sx
- HS 1A: Hand switch
- HS 1B: Hand switch
- SK 1: Speed k
- YI 1B: Event / state indicator
- YAX 1A: Event / state ax

### PU-2 (pump)
- SC 2: Speed controller
- YSX 2A: Event / state sx
- YSX 2B: Event / state sx
- HS 2A: Hand switch
- HS 2B: Hand switch
- SK 2: Speed k
- YI 2B: Event / state indicator
- YAX 2A: Event / state ax

### PU-14 (pump)
- SC 14: Speed controller
- YSX 14A: Event / state sx
- YSX 14B: Event / state sx
- HS 14A: Hand switch
- HS 14B: Hand switch
- SK 14: Speed k
- YI 14B: Event / state indicator
- YAX 14A: Event / state ax

### PU-15 (pump)
- SC 15: Speed controller
- YSX 15A: Event / state sx
- YSX 15B: Event / state sx
- HS 15A: Hand switch
- HS 15B: Hand switch
- SK 15: Speed k
- YI 15B: Event / state indicator
- YAX 15A: Event / state ax

### MILL POND (basin) EL 285.76m

### MOBILE PUMP STATION (package) VENDOR SKID

### Instruments on (not attached)
- XC 1A: Unclassified controller (field)
- XC 1B: Unclassified controller (field)
- XC 2A: Unclassified controller (field)
- XC 2B: Unclassified controller (field)
- XC 14A: Unclassified controller (field)
- XC 14B: Unclassified controller (field)
- XC 15A: Unclassified controller (field)
- XC 15B: Unclassified controller (field)

### Open questions
- Setpoints, ranges and alarm limits for every analog signal.
- Start/stop and duty/standby sequences for motors.
