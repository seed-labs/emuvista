# Resident soul generation with Park-style interviews

Generate a synthetic life interview and a source-linked Markdown Wiki for each
resident. The generator takes a world's resident profiles and a seed story per
resident. It runs outside the simulation and uses Python 3.10+, `python-dotenv` and an
OpenAI-compatible Chat Completions endpoint. Each world decides how its agents
use the resulting records.

Run the commands below from the repository root. To reproduce the original five
resident inputs, use the [E99 example](../../docs/park-style-interviews.md).

## Configure the model

Set the following values in a local `.env` at the repository root, or pass an
existing configuration with `--env-file path/to/model.env`.

```dotenv
LLM_MODEL=gpt-oss-120b
LLM_BASE_URL=http://your-model-host:8000/v1
LLM_API_KEY=your-key
```

Use a base URL reachable from the machine running Python. The generator appends
`/chat/completions`. Shell variables override values in the file.

## Prepare resident profiles and stories

Point `--personas-file` at the world's JSON profile file. It contains a `personas`
array. Each entry needs a stable UUID and a name. `background`, `interests` and
`relationships` are optional and go to the model with the name. The UUID is
used in output filenames. Account details stay out of the model requests.

Example `personas.json` for a new world:

```json
{
  "personas": [
    {
      "id": "2f8185b4-e364-4816-b0be-59a3e532cb55",
      "name": "Morgan",
      "background": "Morgan runs a neighborhood bookshop."
    }
  ]
}
```

Give each resident a seed story as a UTF-8 text file or a JSON object with a
`text` field. You can use an Alterity story or supply your own. For a batch,
create a JSON manifest mapping selected resident UUIDs to seed file paths.
Relative paths resolve from the manifest's directory. For example, save the
following as `seeds.json` next to `stories/morgan.txt`:

```json
{
  "2f8185b4-e364-4816-b0be-59a3e532cb55": "stories/morgan.txt"
}
```

## Run a short interview

The built-in guide has six questions. Each can trigger up to two follow-ups.
This command assumes your `personas.json` and story directory are in the repository
root. Adjust the paths for your world.

```sh
python3 -m emuvista.persona \
  --personas-file personas.json --resident Morgan --seed stories/morgan.txt \
  --same-model --output-dir .runtime/morgan-trial
```

## Run the published Park guide for a batch

Extract the timed prompts from Table 7 of [Park et al., arXiv v1](https://arxiv.org/pdf/2411.10109v1).
The methods section reports 99 scripted questions. Table 7 contains 109 timed
prompts and the extractor preserves them in order. Reuse the resulting guide
for later runs.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install python-dotenv 'pdfplumber==0.11.11'
mkdir -p .runtime/park-guide
curl -fsSL --retry 3 --max-time 60 'https://arxiv.org/pdf/2411.10109v1' \
  -o .runtime/park-guide/park-v1.pdf
python -m emuvista.persona.extract_park_guide \
  .runtime/park-guide/park-v1.pdf .runtime/park-guide/guide.json
```

Run one resident at a time in manifest order. `--max-followups 0` uses exactly
the published prompts. A clean run takes at least 219 model requests per resident,
including Wiki compilation.

```sh
python -m emuvista.persona \
  --personas-file personas.json --seed-manifest seeds.json \
  --guide .runtime/park-guide/guide.json --max-followups 0 --same-model \
  --output-dir .runtime/my-world-interviews --resume
```

Use one process per output directory. Rerun the same command after an interruption.
`--resume` reuses matching completed records and continues any partial one from its
last accepted answer. Use a new directory to regenerate an interview with changed
inputs. Either keep `--same-model` for separate calls to the same model or pass
`--review-env-file path/to/reviewer.env` to use a different model. The reviewer
file uses the same `LLM_` keys, which can be overridden by `REVIEW_LLM_` variables.

The respondent sees the profile, seed and prior accepted answers. The reviewer
gets the profile, seed, accumulated facts and six recent accepted turns. It checks
for explicit factual contradictions and accepts new experiences compatible with
what is known. Rejections are sent back for revision before the next question.

## Use the outputs

The CLI and E99 use the same [interview generator](interview.py).
Each successful interview produces the following files.

| File | Contents |
| --- | --- |
| `<UUID>.json` | Accepted turns, reviews and provenance. |
| `<UUID>.wiki/persona.json` | Profile fingerprint, short overview and topic entries with source question IDs. The compiler labels specific events as `experience` and general self-descriptions as `self-knowledge`. |
| `<UUID>.wiki/wiki/index.md` | Overview and topic links for browsing. |
| `<UUID>.wiki/raw/interview.md` | Original accepted questions and answers. |

[E99](../../experiments/E99_virtual_world_with_agents/README.md#generated-personas)
accepts `--personas path/to/interviews`. Each resident gets their own archive.
DSH includes the overview in the system prompt. The resident can read the Wiki
and original answers as needed. AgentSoul learns from events during the simulation.
