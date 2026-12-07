# Data dictionary: Kaspia plant KPI dataset v1 (SYNTHETIC)

All files are UTF-8 CSV with a header row. Dates are `YYYY-MM-DD`; timestamps are `YYYY-MM-DDTHH:MM` in local plant
time with no daylight-saving changes. Empty cells mean "not applicable" (nullable columns are marked). Durations and
times are in minutes unless stated otherwise.

## 1. Plant, calendar and time conventions

- One plant with three lines and six machines. Line L1 (machining) has two parallel CNC centres, M101 and M102; both
  can run every L1 product. Line L2 (assembly and test) is sequential: the M201 assembly cell feeds the M202 hydro-test
  rig. Line L3 (finishing) is sequential: the M301 powder-coat line feeds the M302 pack station.
- Shifts: S1 06:00-14:00, S2 14:00-22:00, S3 22:00-06:00. **An S3 shift is dated by the day it starts**: the S3 shift
  dated 2026-10-06 runs from 2026-10-06T22:00 to 2026-10-07T06:00, so its event timestamps after midnight carry the
  next calendar date.
- Production runs on weekdays only (`calendar.day_type = workday`). Weekends have no shifts. Days with
  `day_type = plant_holiday` are plant shutdown days: no runs, and one `holiday` row per machine and shift in
  `planned_stops.csv`.
- Each shift includes 30 minutes of paid break and handover that is not planned production time, so a full
  machine-shift has 450 planned minutes. On the clock, the 450 planned minutes start at the shift start (S1 06:00-13:30,
  S2 14:00-21:30, S3 22:00-05:30); the last 30 minutes of each shift are the break and handover allowance.
- A planned stop (`PM`) inside a shift is taken at the start of the shift; the runs of that machine-shift follow it.
- Within a machine-shift, runs follow each other in `run_id` order without gaps. A run's clock span therefore starts
  at the shift start plus any planned stop plus the `planned_busy_min` of the earlier runs of the same machine-shift.

## 2. Material flow and buffers

- **L2.** Seal kits are fitted at M201, one kit per assembly. Each product family has its own kit: `SK-118` (elastomer
  seal kit) on AS-STD and `SK-162` (high-pressure seal kit) on AS-HPX. Stores kits each shift from the oldest lot in
  stock; when a lot runs out during a shift, the next lot is opened. Assemblies wait in a WIP rack before hydro-test at
  M202; the rack was empty at 2026-09-07T06:00. On M201 runs, `material_lot_id` is the seal-kit lot fitted. On M202
  runs, `material_lot_id` is the seal-kit lot of the assemblies under test (lot traceability through the rack). An L2
  run uses one lot; when a machine-shift uses more than one lot of a SKU, it has one run per lot.
  Lineage rule: for every seal-kit lot, the cumulative units tested at M202 never exceed the cumulative good units
  built at M201 with that lot at the end of any shift (WIP is never negative), and the units built at M201 with a lot
  never exceed that lot's `qty_received`.
- **L3.** Coated parts cure and cool on cure racks between M301 and M302. The cure racks decouple M301 and M302 across
  normal shift-to-shift rate variation; rack capacity is 1,500 parts. Opening stock: at 2026-09-07T06:00 the racks
  held 950 coated parts. Rack stock at the end of a shift = 950 + cumulative M301 good units - cumulative
  M302 produced units; it stays between zero and the capacity. On M301 runs, `material_lot_id` is the powder lot; on M302
  runs, it is the carton lot.
- **L1.** On L1 runs, `material_lot_id` is the blank (casting or forging) lot machined.

## 3. Files

Keys are unique unless stated otherwise. FK = foreign key.

### machines.csv (key: machine_id)
| column | meaning |
|---|---|
| machine_id | M101, M102, M201, M202, M301, M302 |
| line_id | L1, L2, L3 |
| line_name | machining, assembly and test, finishing |
| machine_type | cnc_centre, assembly_cell, hydro_test_rig, powder_coat_line, pack_station |
| upstream_machine_id | machine that feeds this one on a sequential line (nullable) |

### products.csv (key: sku_id)
| column | meaning |
|---|---|
| sku_id | VB-STD, VB-MED, VB-HPX (L1), AS-STD, AS-HPX (L2), PK-STD, PK-EXP (L3) |
| line_id | line that makes the SKU |
| description | product description |
| product_family | valve_body, valve_assembly, finished_valve |
| pressure_rating_bar | rated pressure, bar |

### routings.csv (key: machine_id, sku_id)
| column | meaning |
|---|---|
| machine_id, sku_id | FK to machines and products |
| ideal_cycle_min | ideal (standard) cycle time per unit on that machine, minutes |

### operators.csv (key: operator_id)
| column | meaning |
|---|---|
| operator_id | OP-nnn |
| home_line_id | line the operator belongs to |
| home_shift | S1, S2 or S3 |
| start_year | year the operator joined |

Each machine-shift has a regular operator; line relief operators cover absences. One operator works one machine per
shift.

### calendar.csv (key: date)
| column | meaning |
|---|---|
| date | every calendar day 2026-09-07 to 2026-11-29 |
| iso_week | ISO 8601 week number |
| day_type | workday, weekend, plant_holiday |

### production_runs.csv (key: run_id)
One row per run: one machine, one shift, one SKU, booked to one order and one material lot. A machine-shift is split
into runs at SKU changes (and, on L2, when the seal-kit lot changes); every shift starts a new run.
| column | meaning |
|---|---|
| run_id | RN-nnnnnn |
| date, shift | shift date (S3 dated by start day) and shift code |
| machine_id, line_id, sku_id | FKs |
| order_id | FK to production_orders; the order has the same sku_id |
| operator_id | FK to operators |
| material_lot_id | FK to material_receipts; received on or before the run date |
| planned_busy_min | planned production time of the run, minutes |
| run_min | time the machine was running, minutes |
| produced_units | units processed (good plus scrap) |
| good_units | units that passed |
| scrap_units | units rejected at this machine |
| short_stop_count | stops shorter than 3 minutes; their time is inside `run_min` |

### downtime_events.csv (key: event_id)
Logged stops of 3 minutes or more. Stops shorter than 3 minutes are not logged as events; they appear only in
`short_stop_count` and their time stays inside `run_min`. A stop that crosses a run boundary is split into one event
per run; the pieces share an `incident_id` and are contiguous in time.
| column | meaning |
|---|---|
| event_id | EV-nnnnnn |
| incident_id | IN-nnnnnn; identical for the pieces of one stop |
| run_id | FK to production_runs; every event belongs to exactly one run and lies inside that run's clock span |
| machine_id | FK to machines |
| start_ts, end_ts | event start and end |
| duration_min | end_ts minus start_ts, minutes |
| reason_code | see enum list |
| reason_group | equipment, quality, material, organisational, changeover |
| work_order_id | FK to maintenance_work_orders (nullable; short stops usually have none) |
| note | short operator remark (nullable) |

A SKU changeover is a downtime event with `reason_code = CO-SKU` and `reason_group = changeover`, attached to the
incoming run at its start (after the remainder of a stop that began in the previous run, if any).

### planned_stops.csv (key: stop_id)
| column | meaning |
|---|---|
| stop_id | PS-nnnn |
| machine_id | FK |
| date, shift | the machine-shift affected |
| stop_type | PM (planned maintenance) or holiday (plant shutdown) |
| duration_min | planned minutes removed from the machine-shift; 450 for holiday rows |

### quality_rejects.csv (key: run_id, defect_code)
| column | meaning |
|---|---|
| run_id | FK to production_runs |
| defect_code | see enum list |
| reject_units | units rejected for this defect on this run (rows only where > 0) |

### maintenance_work_orders.csv (key: work_order_id)
| column | meaning |
|---|---|
| work_order_id | WO-nnnnn |
| machine_id | FK |
| wo_type | CM (corrective), PM (preventive), CAL (calibration), IMP (improvement) |
| subsystem | machine subsystem the order concerns |
| created_ts | when the order was raised |
| closed_ts | when it was closed (nullable while open) |
| status | open or closed, as at 2026-11-29T23:59 |
| description | maintenance text |

### production_orders.csv (key: order_id)
| column | meaning |
|---|---|
| order_id | SO-nnnnn |
| customer_id | CU-nnnn |
| customer_region | domestic, caspian, nordic, central_europe, middle_east |
| sku_id | FK |
| order_date | date the order was placed |
| due_date | requested date |
| ordered_units | ordered quantity |

Orders placed late in the period may not have started production yet; orders can be part-filled at the end.

### material_receipts.csv (key: material_lot_id)
| column | meaning |
|---|---|
| material_lot_id | LT-nnnnn |
| material_code | BLK-STD, BLK-MED, BLK-HPX (blanks), SK-118, SK-162 (seal kits), PWD-5010 (powder), CTN-40 (cartons), FST-210 (fastener kits), INS-C25, INS-C31 (cutting inserts) |
| supplier_id | SUP-nnn |
| po_date | purchase order date |
| promised_date | supplier's promised delivery date |
| received_date | actual receipt date |
| qty_received | quantity received, in `uom` |
| uom | pcs or kg |
| incoming_qc | accepted, conditional (released for use with a deviation), rejected (returned, never used) |

### shift_logbook.csv (key: log_id)
| column | meaning |
|---|---|
| log_id | LG-nnnnn |
| date, shift | shift of the entry (S3 dated by start day) |
| line_id | FK |
| machine_id | FK (nullable for line-level entries) |
| author_role | operator, shift_lead, maintenance, quality, planner, stores |
| note_text | free text written on the shop floor |

## 4. Enumerations

- `reason_code` (reason_group):
  - equipment: DT-TOOL tooling, DT-CHIP chip conveyor, DT-SPDL spindle, DT-PROG program/offsets, DT-COOL coolant
    system, DT-SENS sensors, DT-PRES press, DT-PNEU pneumatics, DT-JAM part jam/transfer, DT-PUMP test pump, DT-FIXT
    test fixture, DT-HYD hydraulics, DT-CONV conveyor, DT-GUN spray guns, DT-FILT booth filters, DT-OVEN cure oven,
    DT-PRNT printer
  - quality: QC-HOLD (inspection, first-off or calibration hold)
  - material: MAT-WAIT (waiting for material or parts)
  - organisational: ORG-WAIT (waiting for people, forklift or crane)
  - changeover: CO-SKU
- `defect_code` by machine type:
  - cnc_centre: DIM_OOT (dimension out of tolerance), SURF_FINISH, THREAD_DEFECT, BURR, POROSITY
  - assembly_cell: ASSY_MISFIT, TORQUE_LOW, PART_DAMAGE, MISSING_PART
  - hydro_test_rig: HYDRO_LEAK, SEAT_PASSBY, BODY_POROSITY, THREAD_DAMAGE
  - powder_coat_line: COAT_THIN, COAT_RUN, ADHESION, CONTAMINATION
  - pack_station: PRINT_ERROR, PACK_DAMAGE, COUNT_ERROR, BARCODE_FAIL
- `wo_type`: CM, PM, CAL, IMP. `status`: open, closed. `incoming_qc`: accepted, conditional, rejected.
- `stop_type`: PM, holiday. `day_type`: workday, weekend, plant_holiday. `shift`: S1, S2, S3.

## 5. Accounting identities (hold exactly)

- Per run: `run_min + sum(duration_min of events with that run_id) = planned_busy_min`.
- Per run: `good_units + scrap_units = produced_units`; `sum(reject_units for the run) = scrap_units`;
  `produced_units <= floor(run_min / ideal_cycle_min)`; `run_min > 0`.
- Per machine and workday shift: `sum(planned_busy_min of its runs) + sum(duration_min of its planned_stops) = 450`.
  Plant holidays have no runs; their `holiday` rows (450 each) are not part of this sum.
- Every event lies inside its run's clock span; pieces of one incident are contiguous.
- Every foreign key resolves. Every lot on a run was received on or before the run date. Every order on a run exists
  and has the run's SKU.

## 6. KPI definitions (dataset-local)

Higher is better for every KPI except the scrap rate. All ratios are ratios of sums over the rows in scope (never
averages of row-level ratios). `c` is `ideal_cycle_min` from `routings.csv` for the row's machine and SKU.

- Availability A = sum(run_min) / sum(planned_busy_min).
- Performance P = sum(c x produced_units) / sum(run_min).
- Quality (OEE factor) Q_std = sum(c x good_units) / sum(c x produced_units).
- OEE = A x P x Q_std = sum(c x good_units) / sum(planned_busy_min); exact at any aggregation level.
- Scrap rate = sum(scrap_units) / sum(produced_units) (unit-based; reported on its own, not an OEE factor).
- Output rate = sum(produced_units) / (sum(run_min) / 60), units per run hour.
- Good output per planned hour = sum(good_units) / (sum(planned_busy_min) / 60).
- Breakdown: an unplanned stop (any `reason_group` other than changeover) longer than 30 minutes, counted once per
  incident. MTBF = run hours / number of breakdowns. MTTR = breakdown minutes / number of breakdowns.
- Planned time excludes planned stops (`PM`, `holiday`) and the 30-minute break and handover allowance of each shift.
