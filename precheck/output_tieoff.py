"""Finds digital outputs of a custom layout that nothing drives.

The multiplexer buffers uo_out, uio_out and uio_oe, so a floating output leaves the
input of a buffer floating. Each output must reach, through metal, vias, contacts and
poly, a transistor source/drain, VGND, VDPWR or one of the project's input pins.
"""

import re

import klayout.db as pya
from klayout_tools import LayerInfo
from precheck_failure import PrecheckFailure
from tech_data import tieoff_layers

OUTPUT_PIN = re.compile(r"(uo_out|uio_out|uio_oe)\[\d+\]")
INPUT_PIN = re.compile(r"clk|rst_n|ena|(ui_in|uio_in)\[\d+\]")
TIE_SUPPLIES = {"VGND", "VDPWR", "VPWR"}


def parse_lef_pins(lef: str) -> dict[str, list[tuple[str, pya.DBox]]]:
    """Returns {pin name: [(LEF layer, rect in um)]}."""
    pins: dict[str, list[tuple[str, pya.DBox]]] = {}
    name = layer = None
    with open(lef) as f:
        for line in f:
            tokens = line.replace(";", " ").split()
            if not tokens:
                continue
            if tokens[0] == "PIN":
                name = tokens[1]
                pins.setdefault(name, [])
            elif name is None:
                continue
            elif tokens == ["END", name]:
                name = None
            elif tokens[0] == "LAYER":
                layer = tokens[1]
            elif tokens[0] == "RECT":
                x1, y1, x2, y2 = map(float, tokens[-4:])
                pins[name].append((layer, pya.DBox(x1, y1, x2, y2)))
    return pins


def floating_outputs(
    gds: str, lef: str, tech: str, layers: dict[str, LayerInfo]
) -> dict[str, str]:
    """Returns {output pin: reason} for each output that nothing drives."""
    stack = tieoff_layers[tech]
    layout = pya.Layout()
    layout.read(gds)
    l2n = pya.LayoutToNetlist(pya.RecursiveShapeIterator(layout, layout.top_cell(), []))

    def make_layer(name: str) -> pya.Region:
        info = layers[name]
        index = layout.find_layer(info.layer, info.data_type)
        if index is None:
            index = layout.layer(info.layer, info.data_type)
        return l2n.make_layer(index, name)

    diff = pya.Region()
    for name in stack["diff"]:
        diff += make_layer(name)
    poly = make_layer(stack["poly"])
    gate = diff & poly
    sd = diff - poly
    l2n.register(sd, "sd")
    l2n.connect(sd)
    l2n.connect(poly)
    below = [sd, poly]
    metals = {}
    for via_name, metal_name in zip(stack["vias"], stack["metals"]):
        via = make_layer(via_name)
        metal = make_layer(metal_name)
        l2n.connect(via)
        l2n.connect(metal)
        for conductor in below:
            l2n.connect(conductor, via)
        l2n.connect(via, metal)
        below = [metal]
        metals[metal_name.removesuffix(".drawing")] = metal
    l2n.extract_netlist()

    def nets_at(rects: list[tuple[str, pya.DBox]]) -> dict[int, pya.Net]:
        nets = {}
        for lef_layer, rect in rects:
            metal = metals.get(lef_layer)
            if metal is None:
                continue
            for polygon in metal & pya.Region(rect.to_itype(layout.dbu)):
                for piece in polygon.decompose_trapezoids():
                    point = piece.bbox().center().to_dtype(layout.dbu)
                    net = l2n.probe_net(metal, point)
                    if net is not None:
                        nets[net.cluster_id] = net
        return nets

    pin_nets = {name: nets_at(rects) for name, rects in parse_lef_pins(lef).items()}

    floating = {}
    for pin in sorted(filter(OUTPUT_PIN.fullmatch, pin_nets)):
        reason = "no metal at the pin"
        for cluster_id, net in pin_nets[pin].items():
            shared = {
                other
                for other, nets in pin_nets.items()
                if other != pin and cluster_id in nets
            }
            if shared & TIE_SUPPLIES or any(map(INPUT_PIN.fullmatch, shared)):
                break
            if not l2n.shapes_of_net(net, sd, True).interacting(gate).is_empty():
                break
            if "VAPWR" in shared:
                reason = "tied to VAPWR"
            elif reason != "tied to VAPWR":
                reason = "no transistor, VGND or VDPWR on its net"
        else:
            floating[pin] = reason
    return floating


def output_tieoff_check(gds: str, lef: str, tech: str, layers: dict[str, LayerInfo]):
    """Ensure that every digital output is driven or tied off."""
    floating = floating_outputs(gds, lef, tech, layers)
    if floating:
        details = ", ".join(f"{pin}: {reason}" for pin, reason in floating.items())
        raise PrecheckFailure(
            f"{len(floating)} floating digital outputs ({details}). "
            "Connect unused uo_out, uio_out and uio_oe pins to VGND."
        )
