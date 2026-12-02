"""Generate native-shaped, synthetic touch events and an independently timed H.264 sample.

The two timelines below are separate fixture inputs. Video points are painted at
authored frame numbers, never at times calculated from the evdev stream.
"""
import argparse
import json
import os
import subprocess
from pathlib import Path


# Video surface is 160 x 240 at 25 fps. Each point is (x, y) in video pixels.
CONTROLS = {
    "calibration": [0, 0, 160, 16],
    "search": [4, 20, 156, 56],
    "left": [4, 62, 79, 98],
    "right": [80, 62, 156, 98],
    "order": [4, 104, 156, 164],
    "list": [4, 168, 156, 238],
}
VISUAL = [(5, 80, 8), (14, 55, 38), (23, 40, 78), (32, 115, 78),
          (41, 75, 78), (44, 84, 78), (55, 55, 210), (58, 55, 190),
          (60, 55, 173), (68, 80, 133), (77, 90, 135), (93, 90, 135),
          (100, 20, 183), (100, 130, 190), (109, 80, 8)]
# Device time is milliseconds since boot. Each contact lists slot and absolute positions.
CONTACTS = [
    (0, [(10200, 80, 8), (10250, 80, 8)]),
    (0, [(10550, 55, 38), (10600, 55, 38)]),
    (0, [(10900, 40, 78), (10950, 40, 78)]),
    (0, [(11250, 115, 78), (11300, 115, 78)]),
    (0, [(11620, 75, 78), (11670, 75, 78)]),
    (0, [(11740, 84, 78), (11790, 84, 78)]),
    (0, [(12190, 55, 210), (12300, 55, 190), (12400, 55, 173)]),
    (0, [(12700, 80, 133), (12760, 80, 133)]),
    (0, [(13060, 90, 135), (13740, 90, 135)]),
    (0, [(13980, 20, 183), (14100, 20, 183)]),
    (1, [(14000, 130, 190), (14080, 130, 190)]),
    (0, [(14360, 80, 8), (14420, 80, 8)]),
]


def write_events(path, contacts):
    packets = []
    for tracking_id, (slot, points) in enumerate(contacts, 1):
        for index, (stamp, x, y) in enumerate(points):
            packet = [("ABS_MT_SLOT", slot)]
            if index == 0:
                packet.append(("ABS_MT_TRACKING_ID", tracking_id))
            packet.extend([("ABS_MT_POSITION_X", x * 10), ("ABS_MT_POSITION_Y", y * 10)])
            packets.append((stamp, packet))
            if index == len(points) - 1:
                packets.append((stamp + 1, [("ABS_MT_SLOT", slot), ("ABS_MT_TRACKING_ID", 0xffffffff)]))
    with path.open("w", encoding="ascii", newline="\n") as stream:
        for stamp, fields in sorted(packets, key=lambda item: item[0]):
            for code, value in fields:
                stream.write(f"[ {stamp / 1000:.6f}] EV_ABS  {code}  {value:08x}\n")
            stream.write(f"[ {stamp / 1000:.6f}] EV_SYN  SYN_REPORT  00000000\n")


def generate(directory, ffmpeg, core=False, font=None, two_goals=False, typed=False):
    directory = Path(directory).resolve()
    font = Path(font or Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf").resolve(strict=True)
    if not font.name.replace(".", "").replace("-", "").isalnum():
        raise ValueError("Use a font filename with letters, digits, dots or hyphens")
    directory.mkdir(parents=True, exist_ok=False)
    video = directory / "screen.mp4"
    # The single-goal variant selects a visible order by its public test identifier.
    visuals = [(5, 80, 8), (68, 80, 133), (109, 80, 8)] if core else VISUAL
    contacts = [CONTACTS[i] for i in (0, 7, 11)] if core else CONTACTS
    if two_goals:
        visuals = [VISUAL[i] for i in (0, 1, 9, 14)]
        contacts = [CONTACTS[i] for i in (0, 1, 7, 11)]
    labels = {"search": "SEARCH", "left": "PREV", "right": "NEXT",
              "order": "SIM-A001", "list": "LIST", "calibration": "SYNC"}
    filters = []
    if typed in ("keys", "public-keys"):
        labels.update(search="KEY 0", order="KEY 1")
        prefix = "SIM-A0" if typed == "keys" else ""
        states = [(prefix, "lt(n,15)"), (prefix+"0", "between(n,15,68)"), (prefix+"01", "gte(n,69)")]
        for value, visible in states:
            filters.append(f"drawtext=fontfile={font.name}:text=ORDER ID {value}:fontcolor=black:fontsize=10:x=8:y=177:enable='{visible}'")
    elif typed:
        labels["search"] = "IME COMMIT SIM-A001"
        for label, visible in (("ORDER ID", "lt(n,15)"), ("ORDER ID SIM-A001", "gte(n,15)")):
            filters.append(f"drawtext=fontfile={font.name}:text={label}:fontcolor=black:fontsize=10:x=8:y=177:enable='{visible}'")
    for name, (left, top, right, bottom) in CONTROLS.items():
        visibility = ":enable='gte(n,15)'" if two_goals and name == "order" else ""
        filters.append(f"drawbox=x={left}:y={top}:w={right-left}:h={bottom-top}:color=blue:t=2{visibility}")
        filters.append(f"drawtext=fontfile={font.name}:text={labels[name]}:fontcolor=black:fontsize=10:x={left+3}:y={top+2}{visibility}")
    filters.append(f"drawtext=fontfile={font.name}:text=DETAIL-SIM-A001:fontcolor=black:fontsize=12:x=15:y=150:enable='gte(n,69)'")
    for frame, x, y in visuals:
        filters.append(f"drawbox=x={x-2}:y={y-2}:w=5:h=5:color=red:t=fill:enable='eq(n,{frame})'")
    subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin",
                    "-f", "lavfi", "-i", "color=white:s=160x240:r=25:d=4.6",
                    "-vf", ",".join(filters), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(video)], cwd=font.parent, timeout=60, check=True)
    write_events(directory / "getevent.txt", contacts)
    # Independent ground truth for testing the reader. Never consumed to classify events.
    truth = dict(evidence_kind="simulated", fps=25, frames=115, size=[160, 240],
                 serial="SIM-01", raw_ranges=[[0, 1590], [0, 2390]], controls=CONTROLS,
                 visible_markers=[dict(frame=f, pts_ms=f*40, x=x, y=y) for f, x, y in visuals])
    (directory / "fixture-truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    return video


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--core", action="store_true")
    parser.add_argument("--font", help="Path to an installed TrueType font")
    args = parser.parse_args()
    print(generate(args.directory, args.ffmpeg, args.core, args.font))
