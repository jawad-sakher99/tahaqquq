"""A small local page that hands out the same files as the command."""

from typing import Annotated

from fastapi import FastAPI, Query, Response
from fastapi.responses import HTMLResponse

from bank_sim.files import answers_json, payers_csv, statement_name
from bank_sim.generate import generate
from bank_sim.layouts import LAYOUTS

app = FastAPI(title="Tahaqquq bank simulator")

Seed = Annotated[int, Query(ge=0)]
Count = Annotated[int, Query(ge=1, le=20_000)]
LayoutNumber = Annotated[int, Query(ge=1, le=len(LAYOUTS))]

_OPTIONS = "".join(f'<option value="{n}">{n}. {layout.description}</option>' for n, layout in LAYOUTS.items())
_PAGE = f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Bank simulator</title>
<style>body {{ font: 1rem system-ui; max-width: 36rem; margin: 2rem auto; padding: 0 1rem }}
label, input, select {{ display: block; font: inherit; max-width: 100% }} input, select {{ margin-bottom: 1rem }}</style>
<h1>Bank simulator</h1>
<p>Synthetic statements for development. No real bank, person or payment.</p>
<form>
<label for="seed">Seed</label><input id="seed" name="seed" type="number" min="0" value="1" required>
<label for="count">Transactions</label><input id="count" name="count" type="number" min="1" max="20000" value="200" required>
<label for="layout">Layout</label><select id="layout" name="layout">{_OPTIONS}</select>
<button formaction="statement">Statement</button>
<button formaction="payers.csv">Payers</button>
<button formaction="answers.json">Answer key</button>
</form>
</html>"""


def _download(content: bytes, name: str) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(content, media_type="application/octet-stream", headers=headers)


@app.get("/")
def page() -> HTMLResponse:
    return HTMLResponse(_PAGE)


@app.get("/statement")
def statement(seed: Seed = 1, count: Count = 200, layout: LayoutNumber = 1) -> Response:
    return _download(LAYOUTS[layout].render(generate(seed, count).transactions), statement_name(layout))


@app.get("/payers.csv")
def payers(seed: Seed = 1, count: Count = 200) -> Response:
    return _download(payers_csv(generate(seed, count)), "payers.csv")


@app.get("/answers.json")
def answers(seed: Seed = 1, count: Count = 200, layout: LayoutNumber = 1) -> Response:
    return _download(answers_json(generate(seed, count), layout), "answers.json")
