"""Seed tables for the editable 'Part types' and 'Abbreviations' sheets (jacob, 2026-12-03).

Kept inline (not as data files) so the one-folder build needs no extra files. A report's
sheets are read back on the next run, so these seeds are only the starting point.
"""

PART_TYPES_CSV = """\
part_type,macola_patterns,sap_patterns,notes
Screw (fastener),"SCR; SCR,HHC; SCR,SHC; SCR,PHD; SCR,HSS; SCR,HH","screw; hexagon screw; head cap screw; ch.head screw; set screw","Fastener screws only. 'Sealing screw' is a Plug, not a Screw. 'Cyl.-head w. screws' is a Cylinder head."
Plug / sealing screw,"PLUG; FTG,PLUG; CAP,STOPPER","plug; sealing screw; plug for heater","Port closures. SAP 'Sealing screw M24x1,5' closes a port (e.g. where a PRV would go)."
Washer,"WSHR; WSH; WSHR,LOCK; WSHR,SPRG; WSHR,FLAT; WSHR,EXT; WSHR,S; WSHR,THRUST; WSH,THRST","washer; lock washer; spring lock washer; retaining washer","Exception: anything with DIN 7603 is a Sealing ring (Macola 'WSHR,CU,...DIN 7603' = SAP 'Sealing ring DIN 7603')."
Sealing ring,"RING,JOINT; O-RING; WSHR,CU (with DIN 7603); any text with DIN 7603","sealing ring; joint ring; o-ring","Spec override: DIN 7603 anywhere = Sealing ring."
Ring (other),"RING; OIL SPLASHER RING","oil splasher ring; ring","'Oil splasher ring' starts with 'oil' but is a ring, not oil."
Nut,"NUT; NUT,FLG; NUT,HEX","nut",
Bolt,"EYEBOLT","eye bolt; bolt",
Key,"KEY","key; parallel key; gib-headed key",
Gasket,"GSKT; GSKT,VLV; GSKT,CYL HD; GSKT,SUCT; GSKT,CVR; GSKT,TERM PLT; GSKT,BRG CVR; GSKT,FLAT; KIT,GSKT","gasket; gasket set; pakking","SAP sometimes uses Dutch: 'Pakking aansluitplaat' = gasket, terminal plate."
Valve,"VLV; VLV,CHK; VLV,OIL; VLV,SCHR; VLV,CPLT; GRP,VLV","valve; check valve; schrader valve; shut off valve; shut-off valve; sh.-valve; vlv",
Pressure relief valve,"VLV,PRV; PRV","pressure relief valve; relief valve","Kept separate from Valve so a PRV never pairs with a check or service valve."
Valve plate,"PLT,VLV","valve plate","'Valve plate' is a plate, not a valve. 'Gasket valve plate' is a Gasket."
Plate (other),"PLT; PLT,TERM; PLT,GUIDE","terminal plate; plate","Terminal plate etc."
Insulator,"PLT,INSUL; INSUL","insulating foil; insulating","Verify: Macola PLT,INSUL vs SAP 'Insulating foil' (37590405)."
Housing,"HSG","housing","'Housing cover' is a Cover; 'Housing parts' is a group."
Cover,"CVR; CVR,HSG; CVR,BOX; BRNG,CVR; BRG CAP","cover; housing cover; bearing cover","Macola 'BRNG,CVR' = bearing cover (cover, not bearing)."
Bearing / bushing,"BRG; BRG,BSHG; BRNG (not BRNG,CVR)","bearing; slide bearing",
Shaft,"SHFT; SHFT,ECC","shaft; eccentric shaft",
Piston,"PSTN; PSTN,CPLT; ASSY,PSTN/ROD","piston; piston compl.","SAP 'Piston compl. w. con. rod' includes the rod."
Connecting rod,"ROD; ROD,CONN","connecting rod; con. rod; connect. rod (alone)","Only when not part of 'Piston compl.'"
Cylinder head,"HEAD; HEAD,CYL; GRP,HEAD","cyl.-head; cylinder head","Not 'Head cap screw' / 'Ch.head screw' (those are Screws)."
Balance weight,"WGHT; WGHT,BAL","balance weight; weight",
Sleeve / spacer,"SLV; SLV,SPCR; SPCR; SPCR,SCR; SLV,HTR","spacer sleeve; spacer; sleeve",
Flange,"FLG; FLG,BLND; FLG,BLNK; GRP,FLG","flange; blind flange; blind-flange",
Sight glass,"SGHT GLS","sight glass",
Strainer / filter,"STRNR; STRNR,SUCT","strainer; filter; suction gas filter","'Gasket suction strainer' is a Gasket."
Pipe,"PIPE; PIPE,OCR","pipe",
Motor,"MTR; MTR,CPLT","motor; built-in motor","'Motor fixing' is a mounting group (GRP,MTR FXG)."
Heater,"HTR; HTR,CRNKCSE","heater (alone)","SAP 'plug for heater' is a Plug, not a Heater."
Motor protection module,"INT; INT,SE-B3115; INT,SE-B5","protection device; SE-B","Verify: INT = Kriwan/SE-B motor protector."
Terminal / lug,"TERM; TERM,STRIP; TERM,ELEC CONN; LUG; LUG,TERMINAL","terminal","SAP 'Terminal plate' is a Plate; 'Electr.terminal box' is a Terminal box."
Terminal box,"BOX,TERM; GRP,BOX","terminal box; electr.terminal box","Macola BOX is only a terminal box when followed by TERM; otherwise Packaging."
Connector / bridge,"CONN; CONN,BRDG","connector; bridge",
Cable,"CBL; CBL,GND","cable",
Electrical kit,"KIT,ELEC; GRP,ELEC","electr. connect. parts; connect. parts",
Label / nameplate,"LBL; NPLT; LBL,NAMEPLT; SLVR FOIL","label; name plate; bonding sheet; bond. sheet","SAP 'Bonding sheet' = Macola LBL (e.g. 37810316 matched)."
Oil,"OIL; OIL,POE85K","oil; refrigerator oil","Not 'Oil splasher ring' and not 'LBL,OIL' (label)."
Paint / coating,"PNT; PNT,GRN; GRP,PNT","pnt; paint; top coat; primer; hardener; alexit; seevenax",
Instructions,"INSTR; INSTR QR; KIT,INSTR","oper. instr.; operating instructions; acc. kit oper. instr.",
Packaging,"BAG; BAG,POLY; SKID; BOX (not BOX,TERM); GRP,PKG; GRP,PCKG","box (shipping); skid; bag",
Group (skip for suggestions),"GRP (use the second word for display only); KIT (use the second word: KIT,GSKT = Gasket)","housing parts; motor fixing; ... parts","Groups are matched by contents on the Group map, not suggested as single parts."
"""

ABBREVIATIONS_CSV = """\
abbreviation,meaning,confidence,seen_in
SCR,screw,high,Macola
HHC,hex head cap screw (DIN 931/933; SAP 'Hexagon screw'),high,Macola
SHC,socket head cap screw (DIN 912/ISO 4762; SAP 'Head cap screw' / 'Ch.head screw'),high,Macola
PHD,pan head,high,Macola
PH,Phillips,medium,Macola
HSS,hex socket set screw (DIN 916; SAP 'Set screw'),high,Macola
HH,hex head,high,Macola
WSHR / WSH,washer,high,Macola
SPRG,spring,high,Macola
S / LOCK,lock (washer),high,Macola
EXT,external (tooth lock washer),high,Macola
THRST / THRUST,thrust,high,Macola
CU,copper,high,both
MS,brass (German 'Messing'; 'MS ... BRASS' in the same line),high,Macola
BR,brass,high,Macola
ZN / ZINC / zinced,zinc plated,high,both
FST / FSt,spring steel (German 'Federstahl'),medium,both
W/LOCT,with Loctite thread locker (SAP 'with Precote' / '-MK'),medium,Macola
MK / MKL,micro-encapsulated thread locker (German 'mikroverkapselt'),medium,both
GSKT,gasket,high,Macola
pakking,gasket (Dutch),high,SAP
aansluitplaat,terminal plate (Dutch),high,SAP
VLV,valve,high,both
PRV,pressure relief valve,high,Macola
CHK,check,high,Macola
SCHR,Schrader,high,Macola
SERV,service,high,both
CPLT / compl.,complete,high,both
PLT,plate,high,Macola
INSUL,insulating,high,Macola
TERM / TRM,terminal,high,Macola
LBL / LBLS,label(s),high,Macola
NPLT / NAMEPLT,nameplate,high,Macola
HSG,housing,high,Macola
CVR,cover,high,Macola
BRG / BRNG,bearing,high,Macola
BSHG,bushing,high,Macola
SHFT,shaft,high,Macola
ECC,eccentric,high,Macola
PSTN,piston,high,Macola
ROD / CONN,connecting rod,high,Macola
w.con. / connect.,with connecting (rod) / connection,high,SAP
CYL / HD / cyl.-head,cylinder / head,high,both
Ch.head,cheese head (screw),medium,SAP
WGHT / BAL,weight / balance,high,Macola
SLV,sleeve,high,Macola
SPCR,spacer,high,Macola
FLG,flange,high,Macola
BLND / BLNK,blind / blank,high,Macola
SGHT GLS,sight glass,high,Macola
STRNR,strainer,high,Macola
SUCT,suction,high,Macola
MTR,motor,high,Macola
FXG,fixing (mounting),high,Macola
HTR,heater,high,Macola
CRNKCSE,crankcase,high,Macola
INT,motor protection module (Kriwan SE-B; confirmed by Jacob 2026-12-03),high,Macola
CBL,cable,high,Macola
GND / GRNDNG / GRND,ground / grounding,high,Macola
CNDCTR,conductor,high,Macola
BRDG,bridge,high,Macola
ELEC / Electr.,electrical,high,both
FTG,fitting,high,Macola
INSTR / oper. instr.,operating instructions,high,both
acc.,accessory,high,SAP
f.,for,high,SAP
thr.,threaded,medium,SAP
dis. / dist.,distance,high,SAP
sh.-valve,shut-off valve,high,SAP
hp,high pressure (in 'sh.-valve hp'); horsepower elsewhere,medium,SAP
bond. sheet / prot.,bonding sheet (label) / protection,high,SAP
Bitz.gr.,BITZER green,high,SAP
PNT / GRN,paint / green,high,both
DTM,direct-to-metal (paint),high,both
INTERM / RTR,intermediate / rotor,high,Macola
LIQ / INJT / ECO,liquid / injection / economizer,high,Macola
TC / TRNSCRT / TRANSCRIT,transcritical (CO2),high,both
SUBCRI,subcritical,high,SAP
CR2 / crII / 1xcrII / 2xcrII,CRII capacity regulation (1 or 2 heads),medium,both
D30 / D34 / D38 / D41,cylinder bore in mm (4HTE-15 = D34),medium,both
CKH3 / CKH4 / CKHE4 / CKH5 / C4 / B5 / B6,compressor family / size codes,high,both
PWS / HP-PW,part-winding start,medium,both
2NU,motor/voltage code,medium,Macola
ASME / UL,certification,high,both
GRP,group (phantom),high,both
KIT / ASSY,kit / assembly,high,Macola
OBS / OBSOLETE / OBS-REP. / RPLCD / REPL / REPLACED BY / RPLCS / RPLS / REPLACES / USE,obsolete / replaced-by notes: strip before reading the part type,high,Macola
VMI / MOQ / ORDER ROLLS ONLY,purchasing notes: ignore for matching,high,Macola
2T.2N,compressor models 2T.2 / 2N.2 (other models named in a description; confirmed by Jacob 2026-12-03),high,Macola
OCR / T/P/N,unknown: open hand-check item (PIPE OCR; T/P/N on skids),low,both
"""

# Seed rows replaced by newer seed rows when a previous report still has them unchanged
# (jacob's hand check 2026-12-04). Rows Jacob edited are kept as he wrote them.
ABBREVIATION_UPGRADES = {
    ("INT", "motor protection module (Kriwan / SE-B)", "medium", "Macola"): [
        ("INT", "motor protection module (Kriwan SE-B; confirmed by Jacob 2026-12-03)", "high", "Macola")],
    ("OCR / 2T.2N / T/P/N", "unknown: Jacob to fill in", "low", "both"): [
        ("2T.2N", "compressor models 2T.2 / 2N.2 (other models named in a description; confirmed by Jacob "
                  "2026-12-03)", "high", "Macola"),
        ("OCR / T/P/N", "unknown: open hand-check item (PIPE OCR; T/P/N on skids)", "low", "both")],
}
