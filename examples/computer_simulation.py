"""One computer tap opens an order. The detail screen supplies the independent readback."""
from base64 import b64encode
from pathlib import Path


def make_request(root):
    folder = Path(__file__).resolve().parent

    def image(page):
        return b64encode((folder / f"computer-{page}.png").read_bytes()).decode("ascii")

    states = {
        "list": dict(png=image("list"), observation={"page": "list", "rows": ["SIM-A001"]},
                     targets=[dict(bounds=[16, 135, 304, 189], next="detail")]),
        "detail": dict(png=image("detail"), observation={"page": "detail", "order_id": "SIM-A001"}),
    }
    return dict(root=str(root), mode="computer", action="record", evidence_kind="simulated",
                simulation=dict(start="list", states=states), events=[dict(kind="tap", x=120, y=160)])
