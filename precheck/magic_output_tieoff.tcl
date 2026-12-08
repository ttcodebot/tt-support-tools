# Writes <outdir>/<toplevel>_flat.ext, the flat extraction of the GDS with the LEF pins as ports
lassign [lrange $argv 6 10] tech_lef lef gds toplevel outdir
gds read $gds
lef read $tech_lef
lef read $lef -annotate
load $toplevel
flatten ${toplevel}_flat
load ${toplevel}_flat
cd $outdir
extract no all
extract all
exit 0
