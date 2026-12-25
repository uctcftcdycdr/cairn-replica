# Cairn Replica

An independent, minimal implementation of Cairn's blackboard problem-solving
model. Projects hold an origin and goal alongside shared Facts, Intents, and
human Hints. The state is persisted in SQLite and exposed through a small JSON
HTTP API.

This is a clean-room prototype based on Cairn's public architectural description;
it does not include Cairn's worker runtimes, LLM integrations, dispatcher, or
penetration-testing tools. Use it only for problems and systems you are
authorized to assess.

## Run

Requires Python 3.11+ and no third-party packages.

```sh
python -m cairn --db ./cairn.db
```

The server listens on `127.0.0.1:8000` by default. Set `--host 0.0.0.0` only
behind appropriate network controls; this prototype does not provide
authentication.

Open `http://127.0.0.1:8000/` for the responsive web workspace. Create projects,
add Facts, Intents, and Hints, filter the board, and mark a project complete.

## API

- `GET /health` — service status
- `GET /` — web workspace
- `GET /projects` — list projects and entry counts
- `POST /projects` — create a project with `title`, `origin`, and `goal`
- `GET /projects/{id}/board` — read its complete board
- `POST /projects/{id}/facts` — add a confirmed finding (`content`, optional `source`)
- `POST /projects/{id}/intents` — add an exploration direction
- `POST /projects/{id}/hints` — add a human hint
- `POST /projects/{id}/complete` — mark the goal complete

Example:

```sh
curl -X POST http://127.0.0.1:8000/projects \
  -H 'content-type: application/json' \
  -d '{"title":"Demo","origin":"Known starting state","goal":"Reach target state"}'
```

The response includes the project's `id`. Use it in subsequent board and entry
requests. Run the regression tests with `python -m unittest discover -s tests`.

## License

This independent implementation is released under the MIT License. Cairn by
Oritera is a separate project licensed under AGPL-3.0; this repository does not
copy its source code.
